import {useState} from 'react';
import {useResource} from './api';
import {Status} from './components';
import SimulationDialog from './SimulationDialog';
import './styles/prediction-data-preparation.css';

type Field={name:string;requirement:string;unit:string;meaning:string};
type Input={
 key:string;name:string;purpose:string;fields:Field[];processing:string[];model_notice:string;
 connection:{label:string};validation:{label:string};participation:{label:string};can_import:boolean;
};
type Catalog={title:string;notice:string;common_fields:Field[];items:Input[]};

function Fields({fields}:{fields:Field[]}){
 return <dl className="prediction-input-fields">{fields.map(field=><div key={field.name}>
  <dt>{field.name}<span>{field.requirement}</span></dt>
  <dd><span className="prediction-input-unit">{field.unit}</span>{field.meaning}</dd>
 </div>)}</dl>;
}

export default function PredictionDataPreparation(){
 const resource=useResource<Catalog>('/api/v1/operations/prediction-data-catalog',0,30000);
 const [selected,setSelected]=useState<string|null>(null);
 const data=resource.error?null:resource.data;
 const item=data?.items.find(row=>row.key===selected);
 return <section className="prediction-inputs" aria-label="预测数据准备">
  <header className="prediction-inputs-heading"><h2>预测数据准备</h2><p>先看需要什么数据、怎样使用，再接入真实来源。</p></header>
  <Status loading={resource.loading} error={resource.error}/>
  {data&&<>
   <p className="prediction-inputs-notice">{data.notice}</p>
   <div className="prediction-input-list">{data.items.map(row=><article key={row.key} className="prediction-input-row">
    <div className="prediction-input-purpose"><h3>{row.name}</h3><p>{row.purpose}</p></div>
    <dl className="prediction-input-status">
     <div><dt>接入状态</dt><dd>{row.connection.label}</dd></div>
     <div><dt>资料核验</dt><dd>{row.validation.label}</dd></div>
     <div><dt>当前模型</dt><dd>{row.participation.label}</dd></div>
    </dl>
    <button type="button" aria-label={'查看'+row.name+'字段与用途'} onClick={()=>setSelected(row.key)}>字段与用途</button>
   </article>)}</div>
   <p className="prediction-inputs-help">接入数据、核验资料和让模型使用，是三个独立步骤。当前可先查阅字段；真实上传与接口适配尚待实现。</p>
  </>}
  {item&&data&&<SimulationDialog title={item.name+' · 字段与用途'} close={()=>setSelected(null)}>
   <div className="prediction-input-detail">
    <p>{item.purpose}</p>
    <div className="prediction-input-model"><strong>{item.participation.label}</strong><p>{item.model_notice}</p></div>
    <section><h3>所需字段</h3><Fields fields={item.fields}/></section>
    <section><h3>接入后怎样处理</h3><ol>{item.processing.map(text=><li key={text}>{text}</li>)}</ol></section>
    <section><h3>所有来源共同保留的信息</h3><Fields fields={data.common_fields}/></section>
    <p className="prediction-inputs-help">当前仅预留接入设计，尚无此入口的上传或采集功能。</p>
   </div>
  </SimulationDialog>}
 </section>;
}
