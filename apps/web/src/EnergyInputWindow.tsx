import {useEffect, useState} from 'react';
import {fmt, useResource} from './api';
import {EnergyLine} from './EnergyCharts';
import type {EInputs, RawDetail} from './energyTypes';
import {inputRawEndpoint} from './energyInputPresentation';

export default function EnergyInputWindow({input, sourceId, simulationId}: {input: EInputs; sourceId: string; simulationId?: string}) {
  const window = input.window;
  const [origin, setOrigin] = useState('');
  useEffect(() => setOrigin(''), [input.start, window?.item.index]);
  const usedOrigin = window?.points.find(point => point.start === origin);
  const raw = useResource<RawDetail>(origin && usedOrigin?.value !== null && usedOrigin?.value !== undefined && window?.source_kind === 'raw'
    ? inputRawEndpoint(sourceId, origin, input.start, simulationId,(input as EInputs & {run_id?:string}).run_id) : null);
  if (!window) return <section className="energy-input-inspector" aria-label="所选输入来源"><p className="energy-empty">这项输入没有保存可核对的来源窗口。</p></section>;
  const unit = window.item.unit;
  const original = raw.data?.fields.find(field => field.key === window.source_field);

  return <section className="energy-input-inspector" aria-label="所选输入来源">
    <header><h3>{window.item.name}</h3>{origin && <button onClick={() => setOrigin('')}>返回取值窗口</button>}</header>
    {origin ? <>
      <p>{origin.slice(0, 16).replace('T', ' ')} UTC</p>
      {usedOrigin?.value === null || usedOrigin?.value === undefined ? <p className="energy-empty">这个时点未进入所选轮次的输入。</p> : window.source_kind === 'baseline'
        ? <strong>{fmt(window.points.find(point => point.start === origin)?.value)} <small>{unit}</small></strong>
        : raw.error ? <p role="alert">{raw.error}</p>
          : raw.loading ? <p role="status">正在读取原始记录…</p>
            : original ? <dl><div><dt>所选轮次使用值</dt><dd>{fmt(usedOrigin.value, 3)} <small>{original.unit}</small></dd></div><div><dt>{original.name}</dt><dd>{typeof original.value === 'number' ? fmt(original.value) : original.value ?? '缺失'} <small>{original.unit}</small></dd></div><div><dt>原件位置</dt><dd>第{raw.data?.source_row}行</dd></div></dl>
              : <p className="energy-empty">该时段没有对应字段，原值保留为空。</p>}
    </> : <>
      {window.source_available && window.points.length > 1
        ? <EnergyLine label="输入历史取值窗口" height={180} unit={unit} selected=""
            labels={window.points.map(point => point.start.slice(5, 16).replace('T', ' '))}
            lines={[{name: '历史取值', style: 'actual', values: window.points.map(point => point.value)},
              ...(window.item.transform.stat === 'mean' ? [{name: '使用均值', style: 'reference' as const, values: window.points.map(() => window.item.value)}] : [])]}
            onPoint={index => window.points[index] && setOrigin(window.points[index].start)}/>
        : window.source_available && window.points.length === 1
          ? <button onClick={() => setOrigin(window.points[0].start)}>查看{window.points[0].start.slice(5, 16).replace('T', ' ')}的来源记录</button>
          : <p className="energy-empty">{window.source_kind === 'derived' ? '此项由时间或多项数据派生。' : '对应来源缺失。'}</p>}
      <dl>
        <div><dt>使用值</dt><dd>{window.item.display_value || fmt(window.item.value, 3)} <small>{unit}</small></dd></div>
        <div><dt>取值范围</dt><dd>{window.start.slice(5, 16).replace('T', ' ')}—{window.end.slice(5, 16).replace('T', ' ')} UTC</dd></div>
        <div><dt>有效样本</dt><dd>{window.sample_count} / {window.points.length}</dd></div>
        {window.item.formula && <div><dt>计算方式</dt><dd>{window.item.formula}</dd></div>}
      </dl>
    </>}
  </section>;
}
