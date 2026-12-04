export type InputRecordKind = 'current' | 'history';

export function inputWindowRange(start:string,end:string):string {
  const from=start.slice(start.slice(0,4)===end.slice(0,4)?5:0,16).replace('T',' ');
  const to=end.slice(start.slice(0,4)===end.slice(0,4)?5:0,16).replace('T',' ');
  return from+'—'+to+' UTC';
}

export function inputNameParts(name: string): {name: string; detail: string} {
  const [base, ...detail] = name.replace(/^按原模型截零的光伏实际功率/, '光伏出力（原模型截零）').split(' · ');
  return {name: base, detail: detail.join(' · ')};
}

export function inputRecordName(kind?: InputRecordKind): string {
  return kind === 'history' ? '历史预测依据' : '预测依据';
}

export function inputDialogTitle(selection: {start: string; recordKind?: InputRecordKind}): string {
  return selection.start.slice(11, 16) + '时段 · ' + inputRecordName(selection.recordKind);
}

export function captureInputSelection<T extends {sourceId: string; start: string; runId: string | null}>(selection: T): T {
  return {...selection};
}

export function inputEndpoint(simulationId?: string): string {
  return simulationId
    ? '/api/v1/energy/simulations/' + encodeURIComponent(simulationId) + '/inputs'
    : '/api/v1/energy/inputs';
}

export function inputRawEndpoint(sourceId: string, origin: string, target: string, simulationId?: string,runId?:string): string {
  const currentDay = !!simulationId;
  const query = new URLSearchParams(currentDay ? {start: origin} : {source_id: sourceId, start: origin});
  if(runId){query.set('run_id',runId);query.set('target_start',target);}
  return (currentDay ? '/api/v1/energy/simulations/' + encodeURIComponent(simulationId) + '/raw' : '/api/v1/energy/raw') + '?' + query;
}

export function inputPayloadProblem(selection: {start: string; simulationId?: string}, payload: {start: string; simulation_id?: string}): string {
  if (Date.parse(selection.start) !== Date.parse(payload.start)) return '返回输入与所选时段不一致。';
  if (selection.simulationId && payload.simulation_id !== selection.simulationId) return '返回输入与所选轮次不一致。';
  return '';
}
