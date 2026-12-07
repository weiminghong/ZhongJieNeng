import type {EnergyPage} from './energyNavigation';
import './styles/energy-business-framework.css';
export default function EnergyBusinessFlow({navigate}:{navigate:(page:EnergyPage)=>void}){
 const steps:[EnergyPage,string,string][]=[['sites','电厂地图','选择电厂'],['day','预测分析','量价与准确性'],['plan','量价方案','建议与人工审核'],['proposals','改进提案','提出问题与改法'],['corrections','执行纠正','处理与留痕'],['review','效果复盘','结果与下一轮改进']];
 return <nav className="energy-business-flow" aria-label="核心业务流程">{steps.map(([key,title,description],i)=><button type="button" key={key} onClick={()=>navigate(key)}><small>{String(i+1).padStart(2,'0')}</small><strong>{title}</strong><span>{description}</span></button>)}</nav>;
}
