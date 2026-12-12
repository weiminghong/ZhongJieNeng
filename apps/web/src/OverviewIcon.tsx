import {ArrowLeftRight,ClipboardList,SlidersHorizontal,Sun,Tag,TriangleAlert} from 'lucide-react';

const businessIcons={
 pv_day:Sun,pv_update:SlidersHorizontal,price_day:Tag,price_update:ArrowLeftRight,
 risk:TriangleAlert,plan:ClipboardList
};

export default function OverviewIcon({name,size=22}:{name:keyof typeof businessIcons;size?:number}){
 const Icon=businessIcons[name];
 return <Icon aria-hidden="true" size={size} strokeWidth={1.8}/>;
}

export function SolarMark(){
 return <svg className="solar-mark" viewBox="0 0 44 38" fill="currentColor" aria-hidden="true">
  <path d="M14 14a11 11 0 0 1 22-1l-22 5Z" fill="var(--ce-color-chart-price)"/>
  <path d="M0 34 13 21l9-2L8 34Z" opacity=".75"/>
  <path d="M12 34 27 18l10-2-16 18Z"/>
  <path d="M25 34 40 17l4 4-11 13Z" opacity=".85"/>
 </svg>;
}
