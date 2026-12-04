import {validDay} from './energyNavigation';

/** 表示层只格式化时点，不改写输入截止或原始记录。 */
export function utcInstant(value:string|null|undefined):Date|null{
  if(!value||!/(?:Z|[+-]\d{2}:\d{2})$/i.test(value))return null;
  const match=/^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/i.exec(value);
  if(!match||!validDay(match[1])||Number(match[2])>23||Number(match[3])>59||Number(match[4]||0)>59)return null;
  const parsed=new Date(value);return Number.isFinite(parsed.getTime())?parsed:null;
}
export function utcLabel(value:string|null|undefined):string{
  const parsed=utcInstant(value);if(!parsed)return '未记录';
  const iso=parsed.toISOString(),end=parsed.getUTCMilliseconds()?23:parsed.getUTCSeconds()?19:16;
  return iso.slice(0,end).replace('T',' ');
}
export function utcRange(start:string|null|undefined,end:string|null|undefined):string{
  const a=utcInstant(start),b=utcInstant(end);if(!a||!b||b.getTime()<=a.getTime())return '范围待核对';
  const from=a.toISOString(),to=b.toISOString();
  const fromTime=utcLabel(start).split(' ')[1],toTime=utcLabel(end).split(' ')[1];
  if(from.slice(0,10)===to.slice(0,10))return `${from.slice(0,10)} ${fromTime}—${toTime}`;
  const nextMidnight=Date.UTC(a.getUTCFullYear(),a.getUTCMonth(),a.getUTCDate()+1);
  if(b.getTime()===nextMidnight)return `${from.slice(0,10)} ${fromTime}—次日00:00`;
  return `${utcLabel(start)}—${utcLabel(end)}`;
}
export function marketLocalLabel(value:string|null|undefined):string{
  const parsed=utcInstant(value);if(!parsed)return '未记录';
  const parts=new Intl.DateTimeFormat('zh-CN',{timeZone:'America/Los_Angeles',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false,timeZoneName:'shortOffset'}).formatToParts(parsed);
  const values=Object.fromEntries(parts.map(part=>[part.type,part.value]));
  return `${values.month}/${values.day} ${values.hour}:${values.minute} ${values.timeZoneName}`;
}
