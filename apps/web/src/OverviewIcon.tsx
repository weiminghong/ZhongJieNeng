// Original two-tone pictograms used only by the business overview.
const glyphs={
 home:<><rect x="3" y="3" width="7" height="7" rx="1.6" fill="currentColor" fillOpacity=".24"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6" fill="currentColor" fillOpacity=".24"/></>,
 sites:<><path d="m7 13-2 1-3 7 6-2 8 2 6-2-3-6-2 .7" fill="currentColor" fillOpacity=".16"/><path d="M17.5 8c0 4-5.5 9-5.5 9s-5.5-5-5.5-9a5.5 5.5 0 0 1 11 0Z"/><circle cx="12" cy="8" r="1.8"/></>,
 data:<><ellipse cx="12" cy="5.5" rx="8" ry="3.2" fill="currentColor" fillOpacity=".27"/><path d="M4 5.5v13c0 4.2 16 4.2 16 0v-13M4 12c0 4.3 16 4.3 16 0"/></>,
 trend:<><path d="m2 18 7-8 5 4 8-10v16H2" fill="currentColor" fillOpacity=".15" stroke="none"/><path d="m2 18 7-8 5 4 8-10m-5 0h5v5"/></>,
 plan:<><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v3M7 8h7m-7 4h4"/><path d="m12 18 7-7a1.8 1.8 0 0 1 2.6 2.6l-7 7-3.3.7Z" fill="currentColor" fillOpacity=".26"/></>,
 contracts:<><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h10l5 5v3M14 3v6h6M7 9h3m-3 4h5"/><path d="m12 18 3.5 3.2L22 14" strokeWidth="2.3"/></>,
 execution:<><path d="M10 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v4M7 8h7m-7 4h3"/><circle cx="17.2" cy="16.8" r="5.1" fill="currentColor" fillOpacity=".21"/><path d="m15 17 1.5 1.5 2.8-3"/></>,
 review:<><path d="M12 5c-3-2-6-2-10-1v14c3-1 6-1 10 1V5Z" fill="currentColor" fillOpacity=".16"/><path d="M12 5c3-2 6-2 10-1v6"/><circle cx="18" cy="17" r="5"/><path d="M18 14.5v3l1.6.7"/></>,
 pv_update:<><path d="M3 18c2-8 5-9 9-9s6 1 9-5"/><circle cx="3" cy="18" r="2" fill="var(--ce-color-surface)"/><circle cx="12" cy="9" r="2" fill="var(--ce-color-surface)"/><circle cx="21" cy="4" r="2" fill="var(--ce-color-surface)"/></>,
 price_day:<><ellipse cx="8" cy="6" rx="6" ry="3" fill="currentColor" fillOpacity=".14"/><path d="M2 6v11c0 3 8 3.5 10 2M14 6v6M2 11c0 4 12 4 12 0M15 17l7-7m-5 0h5v5"/></>,
 price_update:<><path d="M3 10V8a3 3 0 0 1 3-3h15m-4-4 4 4-4 4M21 14v2a3 3 0 0 1-3 3H3m4-4-4 4 4 4"/></>,
 risk:<><path d="M10 4a2.3 2.3 0 0 1 4 0l8 14a2.2 2.2 0 0 1-2 3H4a2.2 2.2 0 0 1-2-3Z" fill="currentColor" fillOpacity=".12"/><path d="M12 9v5m0 3h.01"/></>
};
type IconName=keyof typeof glyphs|'pv_day';
export default function OverviewIcon({name,size=24}:{name:IconName;size?:number}){
 if(name==='pv_day')return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 40 36" fill="currentColor">
  <g fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round"><path d="M17 2v3M7 5l2 2.5M1.5 12l3 1m23-8-2 2.5M31 12l3-1"/></g>
  <path d="M7 19a10 10 0 0 1 19-5l-10 4-4 1Z" opacity=".92"/>
  <path d="m0 33 7-6h8l-6 6Zm12 0 6-6h8l-4.5 6Zm12.5 0 4.5-6h8l-3 6Z"/>
  <path d="m9 25 6-5 7-1-5 6Zm11 0 5-6 7-1-4.5 7Zm10 0 4-7 6-1-2 8Z" opacity=".77"/>
 </svg>;
 return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{glyphs[name]}</svg>;
}
