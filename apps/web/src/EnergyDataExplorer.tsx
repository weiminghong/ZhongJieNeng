import {useState} from 'react';
import {fmt} from './api';
import {EnergyLine,type Line} from './EnergyCharts';
import type {EContext,Module} from './energyTypes';
import {topics,priceParts,forecastProducts,valueOf,priceField,netLoadReference,relatedTopics,groupForTopic,type Entity,type PricePart,type DataTopic} from './energyDataPresentation';

export default function EnergyDataExplorer({ctx,start,choose,module,openRaw}:{ctx:EContext;start:string;choose:(s:string)=>void;module?:Module;openRaw:(group:string)=>void}){
 const allowed=relatedTopics(module),[choice,setChoice]=useState<DataTopic>(allowed[0]),topic=allowed.includes(choice)?choice:allowed[0];
 const [entity,setEntity]=useState<Entity>('solar'),[part,setPart]=useState<PricePart>('total'),[loadReference,setLoadReference]=useState(false);
 const point=ctx.points.find(p=>p.start===start)||ctx.points[0],selected=point.start.slice(11,16),labels=ctx.points.map(p=>p.hour);
 const meta=topics.find(t=>t.key===topic)!,powerName=entity==='solar'?'光伏':'风电';
 const series=(name:string,field:string|null,style:Line['style']='model'):Line=>({name,style,values:ctx.points.map(p=>field?valueOf(p,field):null)});
 const chart=(name:string,lines:Line[],unit='MW',height=260)=>!lines.some(l=>l.values.some(v=>v!==null))?<p className="energy-empty" role="status">当前来源没有此项数值；原始缺项保留，可查看本时段原值。</p>:<EnergyLine label={name} labels={labels} selected={selected} unit={unit} lines={lines} height={height} onPoint={i=>ctx.points[i]&&choose(ctx.points[i].start)}/>;
 const cell=(name:string,value:number|null,unit='MW')=><div key={name}><dt>{name}</dt><dd>{fmt(value)} <small>{unit}</small></dd></div>;
 const actual=valueOf(point,entity+'_actual_mw'),da=valueOf(point,entity+'_da_forecast_mw');
 const aKey=priceField(part,'da'),rKey=priceField(part,'rt'),a=aKey?valueOf(point,aKey):null,r=rKey?valueOf(point,rKey):null;
 const magnitude=Math.max(1,...priceParts.flatMap(p=>[priceField(p.key,'da'),priceField(p.key,'rt')].map(k=>k?Math.abs(valueOf(point,k)||0):0)));
 return <section className="energy-data-explorer" aria-label="同日同点基础数据">
  <nav className="energy-data-topics" aria-label="基础数据用途">{allowed.map(key=>topics.find(t=>t.key===key)!).map(t=><button key={t.key} aria-current={topic===t.key?'page':undefined} onClick={()=>{setChoice(t.key);window.scrollTo({top:0});}}>{t.name}</button>)}</nav>
  <header className="energy-data-purpose"><div><h3>{meta.name}</h3><p>{meta.purpose}{ctx.mode==='strict'&&<strong> · 原始档案浏览，不代表截止前已知</strong>}</p></div><button onClick={()=>openRaw(groupForTopic(topic))}>查看本时段原值</button></header>
  {topic==='weather'?<div className="energy-weather-grid">{[
   {name:'辐射 · 前一小时均值',unit:'W/m²',fields:[['shortwave_radiation','总短波'],['direct_radiation','直射'],['diffuse_radiation','散射']]},
   {name:'温度',unit:'°C',fields:[['temperature_2m','历史再分析温度']]},
   {name:'云量',unit:'%',fields:[['cloud_cover','历史再分析云量']]},
   {name:'风速',unit:'km/h',fields:[['wind_speed_10m','历史再分析风速']]},
  ].map(g=><section key={g.name}><h4>{g.name}</h4>{chart(g.name+'同点走势',g.fields.map(([k,n],i)=>series(n,k,i===0?'model':i===1?'residual':'reference')),g.unit,160)}</section>)}</div>:<div className="energy-data-focus">
   <div className="energy-data-plot">
    {(topic==='renewables'||topic==='forecasts')&&<><nav className="energy-data-object" aria-label="新能源对象">{(['solar','wind'] as const).map(k=><button key={k} aria-pressed={entity===k} onClick={()=>setEntity(k)}>{k==='solar'?'光伏':'风电'}</button>)}</nav>
     {chart(powerName+(topic==='forecasts'?'各类源预报对照':'来源记录与日前源预报'),[series(powerName+'来源记录',entity+'_actual_mw','actual'),...(topic==='renewables'?[series('日前源预报',entity+'_da_forecast_mw','reference')]:forecastProducts.map((p,i)=>series(p.name,entity+'_'+p.suffix+'_forecast_mw',(['reference','model','residual','human'] as const)[i])))])}
     <p className="energy-data-note">区域新能源来源档案。各预报产品的原发布时间未完整保留，曲线用于同点研究核对。</p>
    </>}
    {topic==='load'&&<><nav className="energy-data-object" aria-label="负荷对照内容"><button aria-pressed={!loadReference} onClick={()=>setLoadReference(false)}>系统负荷对照</button><button aria-pressed={loadReference} onClick={()=>setLoadReference(true)}>研究差额</button></nav>{loadReference?chart('系统负荷减区域新能源研究参考',[{name:'按来源记录计算',style:'actual',values:ctx.points.map(p=>netLoadReference(p,'actual'))},{name:'按源日前预报计算',style:'reference',values:ctx.points.map(p=>netLoadReference(p,'da'))}]):chart('系统负荷来源记录与日前源预报',[series('系统负荷来源记录','load_actual_mw','actual'),series('系统日前负荷预报','load_da_forecast_mw','reference')])}<p className="energy-data-note">系统负荷减去NP15区域光伏、风电，空间范围不同；这一差额仅作研究参考，不作为系统供需平衡。</p></>}
    {topic==='prices'&&<><h4>{priceParts.find(p=>p.key===part)!.name} · 日前与实时小时统计</h4>{chart('所选价格分项同点对照',[series('日前价格分项',aKey,'reference'),{...series('实时小时均值',rKey),tone:'price'},...(rKey?[series('实时小时最低',priceField(part,'rt','min'),'actual'),series('实时小时最高',priceField(part,'rt','max'),'residual')]:[])],'美元/MWh',190)}
     <div className="energy-price-components" aria-label="同小时价格构成"><header><h4>点击分项核对走势</h4><span>日前 / 实时均值 · 美元/MWh · 中线为零</span></header>{priceParts.map(p=>{const ak=priceField(p.key,'da'),rk=priceField(p.key,'rt'),av=ak?valueOf(point,ak):null,rv=rk?valueOf(point,rk):null;return <button key={p.key} aria-pressed={part===p.key} onClick={()=>{setPart(p.key);window.scrollTo({top:0});}}><b>{p.name}</b><span className="energy-price-pair"><i data-market="da" style={{width:Math.abs(av||0)/magnitude*50+'%',left:(av!==null&&av<0?50-Math.abs(av)/magnitude*50:50)+'%'}}/><i data-market="rt" style={{width:Math.abs(rv||0)/magnitude*50+'%',left:(rv!==null&&rv<0?50-Math.abs(rv)/magnitude*50:50)+'%'}}/></span><span>{fmt(av)} / {fmt(rv)}</span></button>;})}</div>
    </>}
   </div>
   <aside className="energy-data-hour" aria-label="基础数据所选小时"><header><h3>{selected}—{point.end.slice(11,16)} <small>UTC</small></h3><span>同一业务日 · 同一来源时段</span></header>
    {(topic==='renewables'||topic==='forecasts')&&<><dl>{cell(powerName+'来源记录',actual)}{forecastProducts.filter(p=>topic==='forecasts'||p.suffix==='da').map(p=>cell(p.name,valueOf(point,entity+'_'+p.suffix+'_forecast_mw')))}</dl>{actual!==null&&da!==null&&<p className="energy-data-delta">来源记录减日前源预报 <b>{fmt(actual-da)} MW</b></p>}<p>此处比较外部源预报；本项目模型结果保留在核心预测页。</p></>}
    {topic==='load'&&<><dl>{cell('系统负荷来源记录',valueOf(point,'load_actual_mw'))}{cell('系统日前负荷预报',valueOf(point,'load_da_forecast_mw'))}{cell('净负荷研究参考',netLoadReference(point,'actual'))}{cell('日前预报研究参考',netLoadReference(point,'da'))}</dl><p>来源缺值时，派生参考保持为空，不补零、不拼接相邻时段。</p></>}
    {topic==='prices'&&<><dl>{cell('日前'+priceParts.find(p=>p.key===part)!.name,a,'美元/MWh')}{cell('实时小时均值',r,'美元/MWh')}{cell('实时减日前',a!==null&&r!==null?r-a:null,'美元/MWh')}</dl>{rKey?<><h4>实时小时内统计</h4><dl className="energy-data-statistics">{[['min','最低'],['max','最高'],['last','末值'],['std','标准差'],['p95','95分位'],['range','极差']].map(([stat,n])=>cell(n,valueOf(point,priceField(part,'rt',stat)!),'美元/MWh'))}</dl></>:<p className="energy-data-missing">原资料未提供实时温室气体分项，相关实时值和价差保留缺项。</p>}<p>小时内统计用于事后波动核对，不是预测区间。</p></>}
   </aside>
  </div>}
 </section>;
}
