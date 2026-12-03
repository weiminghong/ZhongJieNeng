import {cutoffLocal,cutoffMatches} from './simulationTime';
import LiveBusinessClock,{type ContinuousClock} from './LiveBusinessClock';
import useBusinessCutoff from './useBusinessCutoff';
import {replaySession,replayPageUrl,replayStorageKey,liveMode} from './replayContext';
import {selectSimulationTask,simulationTaskPage,simulationStageSelection} from './simulationNavigation';
import SimulationBusiness from './SimulationBusiness';
import HistoricalRecords from './HistoricalRecords';
import IntradayTracking from './IntradayTracking';
import PredictionReadiness from './PredictionReadiness';
import InputFactorView from './InputFactorView';
import BusinessHome from './BusinessHome';
import AutomaticPrediction from './AutomaticPrediction';
import ResearchOutcome from './ResearchOutcome';
import BusinessTable from "./BusinessTable";
import BusinessSelect from "./BusinessSelect";
import { requestKey } from "./requestKey";
import { useEffect, useReducer, useRef, useState } from "react";
import {
  ArrowRight,
  Sun,
  UserRound,
  ChevronDown,
} from "lucide-react";
import { fmt, request, stamp, time, useResource } from "./api";
import { Panel, Status } from "./components";
import Chart, { baseOption, color } from "./Chart";
import {
  businessText,
  sourceLabel,
  stateLabel,
  analysisLabel,
  taskLabel,
} from "./presentation";
import {
  readSelection,
  selectionChange,
  selectionUrl,
  type Selection,
} from "./workspaceState";
import type { Theme } from "./types";
import "./styles/research.css";
import "./styles/settings.css";
import "./styles/unified.css";
import ModelSettings from "./ModelSettings";
import PredictionDetails from "./WorkbenchPredictionDetails";
import PredictionReviewSummary from "./PredictionReviewSummary";
import ReviewHistory from "./WorkbenchReviewHistory";
import OptimizationEvidence from "./OptimizationEvidence";
import DataOverview, { type SourceMetadata } from "./WorkbenchDataOverview";
import AgentEvidence, { type Citation, type AnalysisTool } from "./WorkbenchAgentEvidence";
import EvidenceSnapshotDialog from './EvidenceSnapshotDialog';
import {prepareEvidenceNavigation} from './evidenceNavigation';
import {analysisCommandContext,type SavedAnalysisObject} from './analysisCommandContext';
import type { EvidenceBundle, EvidenceDataLink, EvidenceItem } from './evidenceTypes';
import OptimizationTraining from "./WorkbenchOptimizationTraining";
import BusinessWorkflow from "./BusinessWorkflow";
import FullDataWorkspace,{FullModelContract,FullForecastReference,type DataEvidenceScope} from "./FullDataWorkspace";
import "./styles/full-data.css";
import {WorkbenchNavigation,WorkspaceSectionTabs,ExistingDataGuide,workspaceTitle} from "./WorkspaceStructure";
import DataReadiness from "./WorkbenchDataReadiness";
import KnowledgeWorkspace from "./KnowledgeWorkspace";
import RulesWorkspace from "./RulesWorkspace";
import AgentTaskWorkspace from "./AgentTaskWorkspace";
import type { KnowledgeClause } from "./knowledgeTypes";
import "./styles/knowledge.css";
import OperatingWorkspace from "./OperatingWorkspace";
import AccountInfo from './AccountInfo';
import type {Account} from './AuthGate';
import DateNavigator from "./DateNavigator";
import BusinessCutoffInput from './BusinessCutoffInput';
import DailyForecasts from "./DailyForecasts";

import BoundedSelect from "./BoundedSelect";
import "./styles/operating.css";
import "./styles/workbench-layout.css";
import "./styles/product-polish.css";
import "./styles/workbench-responsive.css";

type Source = {
  default_date?: string;
  key: string;
  name: string;
  domain: string;
  source_mode: string;
  task: string;
  task_name: string;
  unit: string;
  dates: string[];
  available: boolean;
  notice: string;
  can_train: boolean;
  target_points?: number;
  tasks?: {
    id: string;
    name: string;
    unit: string;
    points: number;
    intraday: boolean;
  }[];
};
type Model = {
  alpha: number | null;
  id: string;
  name: string;
  state: string;
  trained: boolean;
  can_predict: boolean;
  can_approve: boolean;
  can_rollback: boolean;
  can_final_audit?: boolean;
  can_guard_power?: boolean;
  retrain_parameter_kind?: "regularization" | "optimization_recipe";
  created_at: string | null;
  scope_label: string;
  score: Score | null;
};
type Score = {
  direction_accuracy?: number;
  balanced_direction_accuracy?: number;
  positive_output?: { n: number; mae: number | null };
  n: number;
  mae: number | null;
  rmse: number | null;
  mbe: number | null;
};
type Point = {
  slot: number;
  start: string;
  actual: number | null;
  predicted: number | null;
  da_price: number | null;
  da_price_status?:string;
  rt_price: number | null;
  pv_actual: number | null;
  quality: string;
};
type Case = {
  id: string;
  slot: number;
  start: string;
  actual: number;
  predicted: number;
  error: number;
  state: string;
  reason: string;
  feedback_id: string | null;
  observation_id: string | null;
};
type Job = {
  id: string;
  display_name: string;
  state: string;
  created_at: string;
  detail: { stage?: string; error?: string; measured_seconds?: number };
};
type Context = {
  context_version: string;
  source: Source;
  date: string;
  model_id: string | null;
  record_id: string | null;
  models: Model[];
  records: {
    id: string;
    name: string;
    model_id: string;
    date: string;
    created_at: string;
  }[];
  points: Point[];
  metrics: Score;
  cases: Case[];
  jobs: Job[];
  comparison: { id: string; name: string; score: Score; n: number }[];
  comparison_notice?: string;
  activity: {
    subject_id: string;
    display_name?: string;
    state: string;
    created_at: string;
    detail: { reason?: string; stage?: string; error?: string };
  }[];
  flow: { name: string; state: string; detail: string }[];
  metadata?: SourceMetadata;
  related?: {
    name: string;
    date: string;
    model: string;
    record: string;
    slot: number;
    tab: string;
  }[];
  checked_at: string;
  capabilities?: {
    train: boolean;
    predict: boolean;
    formal_production: boolean;
    snapshot_actual: boolean;
    analysis_mode: string;
  };
};
export default function Workbench({account,logout}:{account?:Account;logout?:()=>Promise<void>}={}) {
  const [accountOpen,setAccountOpen]=useState(false);const accountButton=useRef<HTMLButtonElement>(null);
  const accountPanel=useRef<HTMLElement>(null);
  useEffect(()=>{if(!accountOpen)return;const pointer=(e:PointerEvent)=>{if(e.target instanceof Node&&!accountPanel.current?.contains(e.target)&&!accountButton.current?.contains(e.target))setAccountOpen(false);};const key=(e:KeyboardEvent)=>{if(e.key==='Escape'){setAccountOpen(false);accountButton.current?.focus();}};document.addEventListener('pointerdown',pointer);document.addEventListener('keydown',key);return()=>{document.removeEventListener('pointerdown',pointer);document.removeEventListener('keydown',key);};},[accountOpen]);

  const [s, change] = useReducer(selectionChange, undefined, () => {
    let saved: Partial<Selection> | undefined;
    try {
      saved =
        JSON.parse(
          sessionStorage.getItem(replayStorageKey("cecep-workbench-selection")) || "null",
        ) || undefined;
    } catch {}
    const selection = readSelection(location.search, saved);
    if(replaySession||liveMode){selection.source='market:shandong';selection.model='';selection.record='';if(!['overview','raw','forecast','intraday','plan','review','runtime'].includes(selection.tab))selection.tab='overview';}
    if(liveMode&&!new URLSearchParams(location.search).has('date'))selection.date='';
    if (location.pathname === "/settings") selection.tab = "settings";
    return selection;
  });
  const [revision, setRevision] = useState(0);
  const [forecastView,setForecastView]=useState('curves');
  const [runControlsOpen,setRunControlsOpen]=useState(false);
  const [reviewView,setReviewView]=useState('prediction');
  const [legacyBusiness,setLegacyBusiness]=useState(()=>!replaySession&&!liveMode&&(new URLSearchParams(location.search).get('history')==='1'||!['raw','runtime'].includes(s.tab)&&['model','ml_model','record','ml_prediction'].some(key=>new URLSearchParams(location.search).has(key))));
  const [checkingEvidence,setCheckingEvidence]=useState(false);
  const [simulationUntil,setSimulationUntil]=useBusinessCutoff(s.date,replayStorageKey('simulation-cutoff'),replayStorageKey('simulation-cutoff-target'));
  const [followLive,setFollowLive]=useState(()=>new URLSearchParams(location.search).get('live_view')!=='saved');
  const holdLive=()=>setFollowLive(false);
  const setBusinessUntil=(v:string)=>{if(liveMode)holdLive();setSimulationUntil(v);};
  const simulationRoute=s.source==='market:shandong'&&['overview','raw','forecast','intraday','plan','review','runtime'].includes(s.tab);
  useEffect(()=>{if(s.source!=='market:shandong'||!s.date||!s.task)return;const family=s.task.includes('intraday')?'intraday':'forecast';sessionStorage.setItem(replayStorageKey('simulation-stage:'+s.source+':'+s.date+':'+family),JSON.stringify({task:s.task,slot:s.slot}));},[s.source,s.date,s.task,s.slot]);
  const historyActive=s.source==='market:shandong'&&(s.tab==='history'||simulationRoute&&legacyBusiness&&!checkingEvidence);
  const showSimulation=simulationRoute&&!legacyBusiness&&!checkingEvidence;
  const [simulationBatch,setSimulationBatch]=useState(()=>new URLSearchParams(location.search).get('batch_id')||sessionStorage.getItem(replayStorageKey('simulation-data-version'))||''),[simulationVersionToken,setSimulationVersionToken]=useState(0);
  useEffect(()=>{sessionStorage.setItem(replayStorageKey('simulation-data-version'),simulationBatch);},[simulationBatch]);
  const foundationCatalog=useResource<{default_batch_id?:string;dates:string[];versions:{id:string;name:string;dates:string[];created_at:string}[];continuous?:ContinuousClock;replay?:{clock_at:string;state:string;start_at:string;target_day:string}}>(s.source==='market:shandong'?'/api/v1/simulation/catalog':null,revision,liveMode?5000:30000);
  const continuous=foundationCatalog.data?.continuous;
  useEffect(()=>{if(!liveMode||!continuous||!followLive||!['overview','raw','forecast','intraday','runtime'].includes(s.tab))return;if(s.date!==continuous.day)change({type:'date',date:continuous.day});if(!cutoffMatches(simulationUntil,continuous.cutoff_at))setSimulationUntil(cutoffLocal(continuous.cutoff_at));if(foundationCatalog.data?.default_batch_id!==simulationBatch)setSimulationBatch(foundationCatalog.data?.default_batch_id||'');},[continuous?.cutoff_at,followLive,s.tab,s.date,simulationUntil]);
  function chooseContinuous(day:string,cutoff:string,follow:boolean){setFollowLive(follow);setSimulationUntil(cutoffLocal(cutoff));setSimulationVersionToken(v=>v+1);change({type:'restore',selection:{...s,date:day,tab:['plan','review','runtime'].includes(s.tab)?'overview':s.tab,model:'',record:''}});}
  const simulationDates=simulationBatch?foundationCatalog.data?.versions.find(v=>v.id===simulationBatch)?.dates:foundationCatalog.data?.dates;
  useEffect(()=>{if(historyActive&&s.tab!=='history')change({type:'tab',tab:'history'});},[historyActive,s.tab]);
  useEffect(()=>{sessionStorage.setItem(replayStorageKey('simulation-cutoff'),simulationUntil);},[simulationUntil]);
  const [sourceFieldGroup,setSourceFieldGroup]=useState('renewable');
  const [demoAccepted,setDemoAccepted]=useState('');
  const demoBlocked=s.source.endsWith(':synthetic')&&demoAccepted!==s.source;
  const [ruleClause, setRuleClause] = useState<KnowledgeClause | null>(null);
  const [theme, setTheme] = useState<Theme>(() =>
    localStorage.getItem("cecep-theme") === "high-contrast-light"
      ? "high-contrast-light"
      : "standard-light",
  );
  const catalog = useResource<{ sources: Source[] }>(
    "/api/v1/workspace/catalog",
    revision,
    30000,
  );
  const noSourceData=!!catalog.data&&catalog.data.sources.some(x=>x.key===s.source&&!x.available);
  const params = new URLSearchParams({
    source_key: s.source,
    task_id: s.task,
    mode: s.mode,
    until: s.until,
    basis: s.basis,
    window: s.window,
  });
  if (s.date) params.set("trading_date", s.date);
  if (s.model&&s.tab!=="overview") params.set("model_id", s.model);
  if (s.record&&s.tab!=="overview") params.set("record_id", s.record);
  const context = useResource<Context>(
    noSourceData||demoBlocked||showSimulation||historyActive||["settings","knowledge","knowledge-graph","operating", "operating-tasks"].includes(s.tab) ? null : "/api/v1/workspace/context?" + params,
    revision,
    10000,
  );
  const c = context.data;
  useEffect(()=>{if(!liveMode&&(showSimulation||historyActive)&&!s.date){const current=catalog.data?.sources.find(x=>x.key===s.source);if(current?.default_date)change({type:'date',date:current.default_date});}},[showSimulation,historyActive,s.date,catalog.data]);
  const [actor, setActor] = useState(
    () => localStorage.getItem("cecep-research-actor") || account?.display_name || "",
  );
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const savedPredictionNotice = useRef<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [alpha, setAlpha] = useState(1);
  const [retrainAlpha, setRetrainAlpha] = useState(10);
  const [casePage, setCasePage] = useState(0);
  const [confirmedKey, setConfirmedKey] = useState("");
  const [auditConfirmedKey, setAuditConfirmedKey] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [answerSections,setAnswerSections]=useState<{title:string;paragraphs:string[]}[]>([]);
  const [answerVersion, setAnswerVersion] = useState("");
  const [businessObject, setBusinessObject] = useState<SavedAnalysisObject | null>(null);
  const [policyRegion,setPolicyRegion]=useState(''),[policyMarket,setPolicyMarket]=useState('');
  const policySelection=useRef('');policySelection.current=JSON.stringify([policyRegion,policyMarket]);
  const [dataEvidenceScope,setDataEvidenceScope]=useState<{scope:string;parameters:DataEvidenceScope;label:string}|null>(null);
  const businessObjectRef=useRef(businessObject);businessObjectRef.current=businessObject;
  useEffect(()=>{setBusinessObject(obj=>obj&&(obj.scope!==`${s.source}:${s.date}`||obj.kind!=='intraday'&&(obj.task!==s.task||obj.model!==s.model||obj.record!==s.record))?null:obj);},[s.source,s.date,s.task,s.model,s.record]);
  const dataEvidenceRef=useRef(dataEvidenceScope);dataEvidenceRef.current=dataEvidenceScope;
  const dataEvidenceKey=`${s.source}:${s.date}:${s.mode}:${s.until}:${s.basis}:${c?.metadata?.source_hash||""}`;
  const [analysisEvidence, setAnalysisEvidence] = useState<{ citations: Citation[]; tools: AnalysisTool[]; notice: string; bundle?: EvidenceBundle }>({ citations: [], tools: [], notice: "" });
  const [snapshotEvidence,setSnapshotEvidence]=useState<{item:EvidenceItem;versionMismatch:boolean}|null>(null);
  const [evidencePage,setEvidencePage]=useState(0);
  const evidenceReturnScroll=useRef<number|null>(null);
  const returningEvidence=useRef(false);
  const evidenceNavigation=useRef<{selection:Selection;sourceHash:string;scrollTop:number;answer:string;answerVersion:string;sections:typeof answerSections;evidence:typeof analysisEvidence;object:typeof businessObject}|null>(null);
  const selectedCase =
    c?.cases.find((x) => x.slot === s.slot) ||
    (s.slot === null ? c?.cases[0] : undefined);
  const scopeKey = [
    s.task,
    s.source,
    s.task,
    s.date,
    s.model,
    s.record,
    s.mode,
    s.until,
    s.basis,
  ].join(":");
  const current = useRef(scopeKey);
  current.current = scopeKey;
  const currentSlot = useRef(s.slot);
  currentSlot.current = s.slot;
  const reasonKey =
    scopeKey +
    ":" +
    (s.tab === "rsi" && selectedCase
      ? selectedCase.id + ":" + c?.context_version
      : s.tab);
  const reason =
    drafts[reasonKey] !== undefined
      ? drafts[reasonKey]
      : s.tab === "rsi"
        ? businessText(selectedCase?.reason || "")
        : "";
  const approvalReason = drafts[scopeKey + ":approval"] || "";
  const hasConfirmed = confirmedKey === reasonKey + ":" + actor;
  useEffect(() => {
    document.querySelector(".unified-workbench .energy-scroll")?.scrollTo({ top: 0 });
  }, [s.tab, s.source, s.date]);
  useEffect(() => {
    const url=new URL('/'+selectionUrl(s),location.origin);
    if(replaySession)url.searchParams.set('replay_session',replaySession);
    if(liveMode){url.searchParams.set('data_mode','live');url.searchParams.set('live_view',followLive?'follow':'saved');}else if(!replaySession)url.searchParams.set('data_mode','historical');
    if((showSimulation||replaySession)&&simulationUntil)url.searchParams.set('cutoff_at',simulationUntil.includes('T')?cutoffLocal(simulationUntil)+':00+08:00':simulationUntil);
    if((showSimulation||replaySession)&&simulationBatch)url.searchParams.set('batch_id',simulationBatch);
    history.replaceState(null, "", url.pathname+url.search);
    sessionStorage.setItem(replayStorageKey("cecep-workbench-selection"), JSON.stringify(s));
    setError("");
    if (savedPredictionNotice.current === s.record) savedPredictionNotice.current = null;
    else setMessage("");
    if(returningEvidence.current&&evidenceNavigation.current){
      const saved=evidenceNavigation.current;returningEvidence.current=false;
      setAnswer(saved.answer);setAnswerVersion(saved.answerVersion);setAnswerSections(saved.sections);setAnalysisEvidence(saved.evidence);setBusinessObject(saved.object);
      evidenceReturnScroll.current=saved.scrollTop;
      evidenceNavigation.current=null;setCheckingEvidence(false);
    } else if(evidenceNavigation.current&&s.tab!=='raw') {evidenceNavigation.current=null;setCheckingEvidence(false);setAnswer("");}
    else if(!evidenceNavigation.current) setAnswer("");
  }, [
    followLive,
    s.source,
    s.task,
    s.date,
    s.tab,
    s.model,
    s.record,
    s.mode,
    s.until,
    s.slot,
    s.basis,
    simulationUntil,
    simulationBatch,
  ]);
  useEffect(()=>{if(s.tab!=='agent'||!c||evidenceReturnScroll.current===null)return;const top=evidenceReturnScroll.current;const frame=requestAnimationFrame(()=>{document.querySelector('.unified-workbench .energy-scroll')?.scrollTo({top});evidenceReturnScroll.current=null;});return()=>cancelAnimationFrame(frame);},[s.tab,!!c,answer]);
  useEffect(() => {
    const index = c?.cases.findIndex((item) => item.slot === s.slot) ?? -1;
    setCasePage(index < 0 ? 0 : Math.floor(index / 6));
  }, [c?.context_version, s.slot]);
  useEffect(() => {
    if (
      !showSimulation && c &&
      c.source.key === s.source &&
      (c.source.task !== s.task ||
        c.date !== s.date ||
        (c.model_id || "") !== s.model ||
        (c.record_id || "") !== s.record)
    )
      change({
        type: "hydrate",
        task: c.source.task,
        date: c.date,
        model: c.model_id || "",
        record: c.record_id || "",
      });
  }, [c?.source.key, c?.source.task, c?.date, c?.model_id, c?.record_id]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("cecep-theme", theme);
  }, [theme]);
  const selectedModel = c?.models.find((m) => m.id === s.model);
  const usesOptimizationRecipe = selectedModel?.retrain_parameter_kind === "optimization_recipe" || (selectedModel?.trained === true && selectedModel.alpha === null && c?.source.domain === "market");
  const canGuardPower = selectedModel?.can_guard_power ?? (selectedModel?.trained === true && selectedModel.alpha !== null);
  const selectedRetrainAlpha =
    retrainAlpha === selectedModel?.alpha
      ? selectedModel?.alpha === 1
        ? 10
        : 1
      : retrainAlpha;
  const title=historyActive?'历史记录':workspaceTitle(s.tab);
  const activeBusinessObject=s.tab==='agent'&&businessObject?.source===s.source&&businessObject.date===s.date?businessObject:null;
  const objectSourceName=activeBusinessObject?catalog.data?.sources.find(item=>item.key===activeBusinessObject.source)?.name||'保存对象的数据来源':'';
  function openEvidenceData(link:EvidenceDataLink,item:EvidenceItem){
    const destination=prepareEvidenceNavigation(s,c?.metadata?.source_hash,link);
    if(destination.kind==='snapshot'){setSnapshotEvidence({item,versionMismatch:true});return;}
    evidenceNavigation.current={selection:{...s},sourceHash:destination.sourceHash,scrollTop:document.querySelector('.unified-workbench .energy-scroll')?.scrollTop||0,answer,answerVersion,sections:answerSections,evidence:analysisEvidence,object:businessObject};
    setCheckingEvidence(true);setSourceFieldGroup(destination.group);
    change({type:'restore',selection:destination.selection});
  }
  function returnToEvidence(){const saved=evidenceNavigation.current;if(!saved)return;returningEvidence.current=true;change({type:'restore',selection:saved.selection});}
  function askPrediction(questionText:string){setBusinessObject(null);setDataEvidenceScope(null);setAnswer('');setAnalysisEvidence({citations:[],tools:[],notice:''});setQuestion(questionText);change({type:'tab',tab:'agent'});}
  async function act(
    action: string,
    extra: Record<string, unknown> = {},
    success = "操作已保存",
  ) {
    if (busy) return;
    if (!actor.trim()) {
      setError("请先填写操作人");
      return;
    }
    const note =
      (["approve", "rollback", "reject", "final_audit", "shadow"].includes(
        action,
      )
        ? approvalReason
        : reason
      ).trim() ||
      (action === "predict"
        ? "按当前来源、模型与日期运行预测"
        : action === "analyze"
          ? question.trim()
          : "");
    if (!note) {
      setError("请填写本次操作依据");
      return;
    }
    const captured = scopeKey;
    const capturedSlot = s.slot;
    const capturedObject=JSON.stringify(businessObject);
    const capturedEvidence=JSON.stringify(dataEvidenceScope);
    const capturedPolicy=policySelection.current;
    setBusy(action);
    setError("");
    setMessage("");
    localStorage.setItem("cecep-research-actor", actor.trim());
    try {
      const r = await request<Record<string, unknown>>(
        "/api/v1/workspace/commands",
        {
          action,
          actor: actor.trim(),
          reason: note,
          mode: s.mode,
          until: s.until,
          basis: s.basis,
          ...(action === 'analyze' ? {policy_scope:{region:policyRegion||null,market:policyMarket||null}} : {}),
          ...(action==="analyze"&&!businessObject&&dataEvidenceScope?.scope===dataEvidenceKey?{analysis_scope:dataEvidenceScope.parameters}:{}),
          ...extra,
          ...(action==='analyze'?analysisCommandContext(s,c?.context_version||'',activeBusinessObject):{source_key:s.source,date:s.date,task_id:s.task,model_id:s.model||null,record_id:s.record||null,context_version:c?.context_version||''}),
        },
      );
      if (current.current !== captured) return;
      if (action === "analyze" && (currentSlot.current !== capturedSlot||JSON.stringify(dataEvidenceRef.current)!==capturedEvidence||JSON.stringify(businessObjectRef.current)!==capturedObject||policySelection.current!==capturedPolicy)) return;
      if (action === "predict") {
        setForecastView("curves");
        const id = String(r.id || "");
        if (id) {
          savedPredictionNotice.current = id;
          change({ type: "record", record: id, model: s.model, date: s.date });
        }
      }
      if (action === "guard_power" && r.id) {
        change({ type: "model", model: String(r.id) });
        change({ type: "tab", tab: "forecast" });
      }
      if (action === "analyze") {
        setEvidencePage(0);
        setAnalysisEvidence({
          citations: Array.isArray(r.citations) ? r.citations as Citation[] : [],
          tools: Array.isArray(r.tools) ? r.tools as AnalysisTool[] : [],
          notice: String(r.knowledge_notice || ""),
          bundle: r.evidence_bundle as EvidenceBundle | undefined,
        });
        setAnswerSections(Array.isArray(r.answer_sections)?r.answer_sections as {title:string;paragraphs:string[]}[]:[]);
        setAnswerVersion(String(r.context_version || c?.context_version || ""));
        setAnswer(
          businessText(
            r.answer_markdown ||
              (r.payload as Record<string, unknown> | undefined)?.answer ||
              "分析结果已保存",
          ),
        );
      }
      setRevision((v) => v + 1);
      setMessage(success);
    } catch (e) {
      if (current.current === captured)
        setError(businessText((e as Error).message));
    } finally {
      setBusy("");
    }
  }
  function note(label = "操作依据", approval = false) {
    const key = approval ? scopeKey + ":approval" : reasonKey;
    const text = approval ? approvalReason : reason;
    return (
      <div className="unified-action-form">
        <label>
          操作人
          <input
            value={actor}
            maxLength={100}
            onChange={(e) => setActor(e.target.value)}
            placeholder="填写姓名"
          />
        </label>
        <label>
          {label}
          <textarea
            rows={2}
            value={text}
            maxLength={4000}
            onChange={(e) =>
              setDrafts((v) => ({ ...v, [key]: e.target.value }))
            }
            placeholder="说明判断依据或本次操作目的"
          />
        </label>
      </div>
    );
  }

  const chart = (kind: "target" | "price" = "target") => (
    <Chart
      theme={theme}
      label={kind === "target" ? "当前范围预测与实际值" : "当前范围电价"}
      onPoint={(index) =>
        change({ type: "slot", slot: c?.points[index]?.slot ?? index })
      }
      option={() => ({
        ...baseOption(),
        xAxis: {
          ...baseOption().xAxis,
          data: c?.points.map((p) => time(p.start)) || [],
        },
        yAxis: {
          ...baseOption().yAxis,
          name: kind === "target" ? c?.source.unit : "元/MWh",
          scale: true,
        },
        series:
          kind === "target"
            ? [
                {
                  name: c?.source.domain === "market" && !selectedModel?.trained ? "参考基线计算" : "模型预测",
                  lineStyle:{color:color("primary"),width:3},itemStyle:{color:color("primary")},z:4,
                  type: "line",
                  symbol: "none",
                  data: c?.points.map((p) => p.predicted) || [],
                },
                {
                  name: "实际值",
                  type: "line",
                  symbol: "none",
                  lineStyle: { type: "dashed",color:color("warning"),width:2 },itemStyle:{color:color("warning")},
                  data: c?.points.map((p) => p.actual) || [],
                },
              ]
            : [
                {
                  name: "历史日前小时价（对齐）",
                  step:"end",
                  type: "line",
                  symbol: "none",
                  data: c?.points.map((p) => p.da_price) || [],
                },
                {
                  name: "历史实时电价",
                  type: "line",
                  symbol: "none",
                  data: c?.points.map((p) => p.rt_price) || [],
                },
              ],
      })}
    />
  );
  const activity = (
    <div className="research-events">
      {c?.activity.length ? (
        c.activity.map((e, i) => (
          <div className="unified-event" key={i}>
            <strong>
              {stateLabel(e.state)} ·{" "}
              {businessText(e.display_name || "业务操作")}
            </strong>
            <p>
              {businessText(
                e.detail.reason ||
                  e.detail.stage ||
                  e.detail.error ||
                  "进展已记录",
              )}
            </p>
            <time>{stamp(e.created_at)}</time>
          </div>
        ))
      ) : (
        <p className="research-empty">当前数据范围暂无操作记录。</p>
      )}
    </div>
  );
  return (
    <div className={"energy-shell research-shell unified-workbench"+((showSimulation||historyActive)?" simulation-shell":"")}>
      <aside className="energy-sidebar" aria-label="业务导航">
        <a
          className="energy-brand"
          href="?tab=overview"
          onClick={(e) => {
            e.preventDefault();
            change({ type: "tab", tab: "overview" });
          }}
        >
          <Sun size={26} />
          <strong>
            中节能<span>光伏研究工作台</span>
          </strong>
        </a>
        <WorkbenchNavigation tab={s.tab} navigate={tab=>{if(tab!=='history')setLegacyBusiness(false);if(tab==='review')setReviewView('prediction');if(s.source==='market:shandong'&&['forecast','intraday'].includes(tab)){let remembered;try{remembered=JSON.parse(sessionStorage.getItem(replayStorageKey('simulation-stage:'+s.source+':'+s.date+':'+tab))||'null');}catch{}change({type:'restore',selection:simulationStageSelection(s,tab,remembered)});}else change({type:'tab',tab});}} source={s.source} changeSource={source=>{setDemoAccepted('');change({type:'source',source});change({type:'tab',tab:'raw'});}}/>
        {!showSimulation&&!historyActive&&<div className="energy-sidebar-bottom">
          <p>数据、预测与复核在同一范围接续</p>
        </div>}
      </aside>
      <main className={'energy-main '+(!["settings","operating","operating-tasks","knowledge","knowledge-graph"].includes(s.tab)?'has-context-controls':'')}>
        <header className="energy-heading">
          <div className="energy-page-title">
            <h1>{title}</h1>
            {["operating", "operating-tasks"].includes(s.tab) && <span className="badge info">浙江经营资料 · 按画像与账期核对</span>}
            {(c||showSimulation||historyActive) && !activeBusinessObject && !["settings", "operating", "operating-tasks", "knowledge", "knowledge-graph"].includes(s.tab) && (
              <span
                className={`badge ${c?.source.source_mode === "synthetic" ? "warning" : "info"}`}
              >
                {liveMode?"连续模拟输入":replaySession?"模拟输入":sourceLabel(showSimulation||historyActive?"public_reference":c!.source.source_mode)}
              </span>
            )}
          </div>
          <div className="energy-actions">
            {historyActive&&<button className="business-history-button" onClick={()=>{setLegacyBusiness(false);change({type:"tab",tab:"overview"});}}>返回当前业务</button>}
            {account&&<button className="workbench-user" ref={accountButton} type="button" aria-label="账户信息" title="账户信息与显示偏好" aria-expanded={accountOpen} aria-controls="workbench-account-info" onClick={()=>setAccountOpen(v=>!v)}><span className="workbench-user-icon"><UserRound size={18}/></span><span className="workbench-user-label"><strong>{account.display_name}</strong></span><ChevronDown size={14}/></button>}
          </div>
        {account&&accountOpen&&<aside ref={accountPanel} id="workbench-account-info" className="workbench-account-panel" aria-label="账户信息"><AccountInfo account={account} close={()=>{setAccountOpen(false);accountButton.current?.focus();}} logout={logout} theme={theme} setTheme={setTheme}/></aside>}
        </header>
        {!activeBusinessObject && !["settings", "operating", "operating-tasks", "knowledge", "knowledge-graph"].includes(s.tab) && (
          <div
            className="energy-filters unified-filters"
            aria-label="统一业务范围"
          >
            {showSimulation&&foundationCatalog.data&&foundationCatalog.data.versions.length<=1?<span className="business-source-context">{replaySession?'模拟接入数据':'山东公开数据'} · {foundationCatalog.data.versions[0]?.name||'当前版本'}</span>:showSimulation&&foundationCatalog.data?<label><span>数据版本</span><BusinessSelect aria-label="业务数据版本" value={simulationBatch} onChange={e=>{setSimulationBatch(e.target.value);setSimulationVersionToken(n=>n+1);}}><option value="">业务日最新可用版本</option>{foundationCatalog.data.versions.map(v=><option key={v.id} value={v.id}>{v.name} · 整理于 {stamp(v.created_at)}</option>)}</BusinessSelect></label>:<label>
              <span>数据范围</span>
              <BusinessSelect
                aria-label="数据范围"
                value={s.source}
                onChange={(e) =>
                  change({ type: "source", source: e.target.value })
                }
              >
                {catalog.data?.sources.filter(x=>s.source.startsWith("market:")?x.key===s.source:x.source_mode===(s.source.endsWith(":synthetic")?"synthetic":"production")).map((x) => (
                  <option key={x.key} value={x.key}>
                    {x.name}
                    {!x.available ? " · 暂无数据" : ""}
                  </option>
                ))}
              </BusinessSelect>
            </label>}
            {!showSimulation&&!historyActive&&!["intraday","raw","supply","overview","analytics","flow","plan", "settlement", "review", "knowledge", "knowledge-graph", "rules", "agent-tasks"].includes(s.tab) && <>
            <label>
              <span>预测任务</span>
              <BusinessSelect
                disabled={context.loading}
                aria-label="预测任务"
                value={s.task || c?.source.task || ""}
                onChange={(e) => change({ type: "task", task: e.target.value })}
              >
                <option value="">选择任务</option>
                {c?.source.tasks?.filter(x=>!x.intraday||x.id===s.task).map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </BusinessSelect>
            </label>
            </>}
            <label>
              <span>业务日期</span>
              <DateNavigator dates={showSimulation?(simulationDates||(replaySession?[]:catalog.data?.sources.find(x=>x.key===s.source)?.dates)||[]):(c?.source||catalog.data?.sources.find(x=>x.key===s.source))?.dates||[]} value={s.date} onChange={date=>{const record=continuous?.history.find(h=>h.target_day===date);if(liveMode&&record)chooseContinuous(date,record.simulated_at,false);else if(!liveMode)change({type:'date',date});}}/>

            </label>
            {!showSimulation&&!historyActive&&!["intraday","raw","supply","overview","flow","analytics", "plan", "settlement", "review", "knowledge", "knowledge-graph", "rules", "agent-tasks"].includes(s.tab) && <>
            <label>
              <span>模型</span>
              <BoundedSelect defaultGroup="已训练模型"
                disabled={context.loading}
                aria-label="预测模型"
                value={s.model}
                onChange={(e) =>
                  change({ type: "model", model: e.target.value })
                }
              >
                <option value="">选择模型</option>
                {c?.models.map((m) => (
                  <option key={m.id} value={m.id} data-group={m.trained?"已训练模型":"参考基线"}>
                    {businessText(m.name)} · {m.trained?"已训练":"参考基线"} · {m.created_at?stamp(m.created_at):"既有版本"}
                  </option>
                ))}
              </BoundedSelect>
            </label>
            </>}
            {!showSimulation&&!historyActive&&!["intraday","overview","plan", "settlement", "review", "knowledge", "knowledge-graph", "rules", "agent-tasks"].includes(s.tab) && <>
            <label>
              <span>查看方式</span>
              <select
                aria-label="查看方式"
                disabled={["plan", "settlement", "review"].includes(s.tab)}
                value={s.mode}
                onChange={(e) =>
                  change({
                    type: "view",
                    mode: e.target.value as Selection["mode"],
                    until: s.until,
                  })
                }
              >
                <option value="post">历史复盘</option>
                <option value="live">查看已到数据</option>
                <option value="replay">按时点查看</option>
              </select>
            </label>
            </>}
            {!showSimulation&&!historyActive&&s.mode === "replay" && !["knowledge", "knowledge-graph", "rules", "agent-tasks"].includes(s.tab) && (
              <label>
                <span>截至</span>
                <input
                  aria-label="查看截止时间"
                  type="time"
                  value={s.until}
                  onChange={(e) =>
                    e.target.value &&
                    change({
                      type: "view",
                      mode: s.mode,
                      until: e.target.value,
                    })
                  }
                />
              </label>
            )}
            {showSimulation&&<label><span>信息截止</span><BusinessCutoffInput day={s.date} value={simulationUntil} onChange={setBusinessUntil} min={foundationCatalog.data?.replay?.start_at.slice(0,16)} max={foundationCatalog.data?.replay?.clock_at.slice(0,16)}/></label>}
          </div>
        )}
        {activeBusinessObject&&<div className="energy-filters unified-filters rag-object-scope" aria-label="保存对象分析范围"><div><span>分析对象</span><strong>{businessText(activeBusinessObject.name)}</strong></div><div><span>数据来源与日期</span><strong>{businessText(objectSourceName)} · {activeBusinessObject.date}</strong></div><div><span>对象所属任务</span><strong>{taskLabel(activeBusinessObject.task)}</strong></div>{activeBusinessObject.kind==='intraday'&&<><div><span>日前保存基线</span><strong>{businessText(activeBusinessObject.baselineName||'本次修订绑定的日前基线')}</strong></div><div><span>输入已知截止</span><strong>{activeBusinessObject.cutoff||'按保存修订核对'}</strong></div></>}</div>}
        <div className="energy-scroll">
          {showSimulation&&simulationBatch&&foundationCatalog.data&&!foundationCatalog.data.versions.some(v=>v.id===simulationBatch)&&<section className="simulation-mismatch" role="status"><strong>所选数据版本当前不可用</strong><p>请重新选择当前业务日可访问的数据版本；保存的历史对象仍保留原值。</p><button onClick={()=>{setSimulationBatch('');setSimulationVersionToken(n=>n+1);}}>使用业务日可用版本</button></section>}
          {liveMode&&continuous&&<LiveBusinessClock data={continuous} following={followLive&&["overview","raw","forecast","intraday","runtime"].includes(s.tab)} until={simulationUntil} choose={chooseContinuous} changed={()=>setRevision(v=>v+1)}/>}
          {replaySession&&<section className="replay-context-bar" aria-label="模拟输入范围"><div><strong>当前使用模拟输入</strong><span>沿用现有业务流程；人工录入另有标记，结果单独保存。</span>{foundationCatalog.data?.replay&&<small>输入已推进到 {cutoffLocal(foundationCatalog.data.replay.clock_at).replace('T',' ')} · {foundationCatalog.data.replay.state==='playing'?'播放中，请暂停后处理方案':'已暂停或结束'}</small>}</div><a href={replayPageUrl()}>返回模拟录入与推进</a><a href="/?source=market%3Ashandong&tab=overview">退出模拟范围</a></section>}

          {!showSimulation&&!historyActive&&<WorkspaceSectionTabs tab={s.tab} navigate={tab=>change({type:'tab',tab})}/>}
          {checkingEvidence&&s.tab==='raw'&&<div className="rag-return-bar" role="status"><span>正在核对本次分析引用的数据，选中时段和字段分组已保留。</span><button type="button" onClick={returnToEvidence}>返回分析结论</button></div>}
          {snapshotEvidence&&<EvidenceSnapshotDialog evidence={snapshotEvidence.item} versionMismatch={snapshotEvidence.versionMismatch} close={()=>setSnapshotEvidence(null)}/>}
          {["learning","rsi"].includes(s.tab)&&<p className="research-qualification">这里保留已有模型与审核记录及原有维护入口。本轮研究直接使用现有模型，不执行训练、重训或模型反馈迭代。</p>}

          {demoBlocked?<section className="research-qualification"><h2>隔离的合成演示</h2><p>这里的出力、天气、电价、合同和金额是合成示例，不会作为已有公开数据或真实场站业务。生产资料缺失时不会自动改用这些示例。</p><button onClick={()=>setDemoAccepted(s.source)}>明确查看合成演示</button><button onClick={()=>{change({type:'source',source:'market:shandong'});change({type:'tab',tab:'raw'});}}>返回已有公开数据</button></section>:null}

          {!demoBlocked&&(historyActive ? <HistoricalRecords key={s.source+":"+s.date} source={s.source} day={s.date} task={s.task} model={s.model} record={s.record} theme={theme}/> : showSimulation ? (<SimulationBusiness key={s.source+':'+s.date} versionChangeToken={simulationVersionToken} batchId={simulationBatch} setBatch={setSimulationBatch} day={s.date} until={simulationUntil} setUntil={setBusinessUntil} holdLive={liveMode?holdLive:undefined} stage={s.tab} task={s.task} slot={s.slot} theme={theme} selectTask={task=>change({type:'restore',selection:{...selectSimulationTask(s,task),tab:simulationTaskPage(s.tab,task)}})} selectSlot={slot=>change({type:'slot',slot})} navigate={(tab,task,slot)=>{if(replaySession&&!['overview','raw','forecast','intraday','plan','review','runtime'].includes(tab)){location.assign('/?'+new URLSearchParams({source:'market:shandong',tab,date:s.date}));return;}change({type:'restore',selection:{...s,tab,task:task||s.task,slot:slot??s.slot}});}} selectDay={(date,task)=>{const record=continuous?.history.find(h=>h.target_day===date);if(liveMode){if(!record)return;holdLive();setSimulationUntil(cutoffLocal(record.simulated_at));setSimulationVersionToken(v=>v+1);}change({type:'restore',selection:{...selectSimulationTask(s,task),date,tab:task.includes('intraday')?'intraday':'forecast',slot:null}});}} nextDay={replaySession?undefined:liveMode?foundationCatalog.data?.dates.filter(d=>d>s.date).sort()[0]:catalog.data?.sources.find(x=>x.key===s.source)?.dates.filter(d=>d>s.date).sort()[0]}/>) : ["operating", "operating-tasks"].includes(s.tab) ? (
            <><section className="research-qualification"><h2>扩展场站接入与缺口核对</h2><p>项目目标为岚能112MW、凌光82MW等浙江光伏场站，岚能先行。当前主流程使用已有山东区域公开数据；本页的合同、回执、计量及账单接口属于后续接入，未提供的资料明确标缺，不用研究数据代替。</p></section>            <OperatingWorkspace initialSection={s.tab === "operating-tasks" ? "tasks" : "readiness"} theme={theme} navigate={(tab) => change({type:"tab",tab})} /></>
          ) : s.tab === "settings" ? (
            <ModelSettings />
          ) : ["knowledge", "knowledge-graph"].includes(s.tab) ? (
            <KnowledgeWorkspace key={s.source} source={s.source} initialRegion={s.source.startsWith("market:")?"山东":"浙江"} date={s.date || c?.date || ""} graph={s.tab === "knowledge-graph"} theme={theme} businessObject={businessObject?.scope === `${s.source}:${s.date}` ? businessObject : null} draftRule={(clause) => { setRuleClause(clause); change({ type: "tab", tab: "rules" }); }} />
          ) : s.tab === "rules" ? (
            <RulesWorkspace key={`${s.source}:${s.date}`} source={s.source} date={s.date || c?.date || ""} clause={ruleClause} chooseKnowledge={() => change({ type: "tab", tab: "knowledge" })} />
          ) : s.tab === "agent-tasks" ? (
            <AgentTaskWorkspace key={`${s.source}:${s.date}`} selection={s} openOutput={(task, kind) => {
              const prediction = task.outputs.prediction_id || task.request.record_id;
              const model = task.outputs.model_id || task.request.model_id;
              if (s.task !== "pv_day_ahead_reference") change({ type: "task", task: "pv_day_ahead_reference" });
              if (prediction && model) change({ type: "record", record: prediction, model, date: s.date });
              if (task.outputs.plan_id) sessionStorage.setItem(`cecep-business-plan:${s.source}:${s.date}`, task.outputs.plan_id);
              change({ type: "tab", tab: kind });
            }} />
          ) : (
            <>
              <Status
                loading={context.loading || catalog.loading}
                error={context.error || catalog.error}
              />
              {noSourceData&&<Panel title="这个资料范围尚未接入数据"><p className="research-empty">没有可用的场站记录、观测或模型输入；页面保持为空，不借用公开研究或合成演示资料。</p><div className="research-filters"><button onClick={()=>{change({type:'source',source:'market:shandong'});change({type:'tab',tab:'raw'});}}>查看已有公开数据</button><button onClick={()=>change({type:'tab',tab:'operating'})}>查看后续接入与缺口</button></div></Panel>}
              {c && (
                <>
                  {!activeBusinessObject && !["intraday","overview","plan", "settlement", "review"].includes(s.tab) && <>
                  <p className="unified-scope-notice">
                    <strong>{["raw","supply","analytics","overview","flow"].includes(s.tab)?"已有21列公开历史数据":c.source.task_name+" · "+c.source.unit}</strong><span>{c.source.notice}</span>
                  </p>
                  </>}
                  {error && (
                    <p className="inline-error" role="alert">
                      {error}
                    </p>
                  )}
                  {message && (
                    <p className="inline-success" role="status">
                      {message}
                    </p>
                  )}
                  {busy && <p role="status">正在处理，请稍候…</p>}
                  {!c.source.available ? (
                    <Panel title="该范围尚无可用数据">
                      <p>
                        当前来源没有已接入记录。请选择其他范围，或在完成真实数据接入后继续。
                      </p>
                    </Panel>
                  ) : (
                    <>
                      {s.tab==="overview"&&(c.source.domain==="market"?<BusinessHome source={s.source} date={c.date} revision={String(revision)} navigate={tab=>change({type:'tab',tab})} openPrediction={(task,slot)=>{setForecastView('curves');change({type:'task',task:task.task});change({type:'date',date:c.date});if(task.record_id&&task.model_id)change({type:'record',record:task.record_id,model:task.model_id,date:c.date});if(slot!==undefined)change({type:'slot',slot});change({type:'tab',tab:'forecast'});}} openPlan={(plan,review,issueId)=>{if(issueId)sessionStorage.setItem(`cecep-review-issue:${s.source}:${plan.date}:${plan.id}`,issueId);sessionStorage.setItem(`cecep-business-plan:${s.source}:${plan.date}`,plan.id);change({type:'task',task:plan.task});change({type:'record',record:plan.record_id,model:plan.model_id,date:plan.date});if(review)setReviewView('study');change({type:'tab',tab:review?'review':'plan'});}}/>:<Panel title="当前来源的业务入口"><p>此来源不包含21列区域研究数据，请核对实际接入范围。</p><button onClick={()=>change({type:'tab',tab:'raw'})}>查看当前来源数据</button></Panel>)}
                      {s.tab === "raw" && c.source.domain !== "market" && (
                        <>
                        <DataReadiness selection={s} revision={`${revision}:${c.context_version}`} />
                        <DataOverview
                          key={s.source + ":" + s.task}
                          source={c.source}
                          metadata={c.metadata}
                          points={c.points}
                          date={c.date}
                          model={s.model}
                          record={s.record}
                          basis={s.basis}
                          revision={`${revision}:${c.context_version}`}
                        />
                        <Panel
                          title="当前范围的分时数据"
                          subtitle="数据范围、日期和模型均使用上方同一选择。选择时段后可继续预测分析或复核。"
                        >
                          <p className="research-help">实际值状态仅描述当前预测目标。日前价格按原始小时记录显示，不重复补成15分钟标签；价格完整性请看上方按小时的用途检查。</p>
                          <DataTable
                            points={c.points}
                            unit={c.source.unit}
                            slot={s.slot}
                            choose={(slot) => change({ type: "slot", slot })}
                          />
                          <button
                            onClick={() => change({ type: "tab", tab: "rsi" })}
                          >
                            复核所选时段
                            <ArrowRight size={14} />
                          </button>
                        </Panel>
                        </>
                      )}
                      {s.tab==='raw'&&c.source.domain==='market'&&<ExistingDataGuide navigate={tab=>change({type:'tab',tab})}/>}

                      {["raw","supply"].includes(s.tab) && c.source.domain === "market" && <FullDataWorkspace key={s.source+":"+s.date} date={c.date} sourceHash={checkingEvidence?evidenceNavigation.current?.sourceHash:c.metadata?.source_hash} mode={s.mode} until={s.until} theme={theme} stage={s.tab==="raw"?"data":"analysis"} selectedSlot={s.slot} initialSlice={sourceFieldGroup} focusRecords={checkingEvidence} navigate={tab=>change({type:"tab",tab})} selectSlot={(slot,fieldGroup)=>{if(fieldGroup)setSourceFieldGroup(fieldGroup);change({type:"slot",slot});}} ask={(parameters,label)=>{setDataEvidenceScope({scope:dataEvidenceKey,parameters,label});setBusinessObject(null);setAnswer("");setAnswerVersion("");setAnalysisEvidence({citations:[],tools:[],notice:""});setQuestion("请结合当前21列已有数据、原始日历、完整小时价格和源预测偏差核对证据，区分相关线索与因果，不修改模型或下载资料。");change({type:"tab",tab:"agent"});}}/>}
                      {s.tab === "supply" && c.source.domain !== "market" && <Panel title="当前来源没有21列区域数据"><p className="research-empty">请选择已有区域公开历史数据；不使用其他来源补齐场站数据。</p></Panel>}
                      {s.tab==='review'&&<><div className="research-filters"><button type="button" onClick={()=>askPrediction('请复盘当前预测与实际观测的偏差，区分已验证数值、相关线索和待核原因，并列出对应数据与原文依据。')}>分析当前预测复盘依据</button></div><nav className="workspace-section-tabs" aria-label="复盘对象"><button aria-current={reviewView==='prediction'?'page':undefined} onClick={()=>setReviewView('prediction')}>预测与观测复盘</button><button aria-current={reviewView==='study'?'page':undefined} onClick={()=>setReviewView('study')}>明确选择研究方案复盘</button></nav>{reviewView==='prediction'&&<PredictionReviewSummary points={c.points} unit={c.source.unit} recordName={businessText(c.records.find(r=>r.id===s.record)?.name||'尚未选择保存预测')} modelName={businessText(selectedModel?.name||'尚未选择模型')} mae={c.metrics.mae} open={()=>{setForecastView('contract');change({type:'tab',tab:'forecast'});}}/>}</>}

                      {(s.tab==='plan'||["settlement"].includes(s.tab)||(s.tab==='review'&&reviewView==='study')) && <BusinessWorkflow
                        key={`${s.source}:${s.date}`}
                        selection={s}
                        stage={s.tab as "plan" | "settlement" | "review"}
                        theme={theme}
                        revision={`${revision}:${c.context_version}`}
                        bindPrediction={(prediction) => {
                          if (s.task !== prediction.task) change({ type: "task", task: prediction.task });
                          change({ type: "record", record: prediction.record_id, model: prediction.model_id, date: prediction.date });
                        }}
                        navigate={(tab) => { if(tab==="review")setReviewView("study");if (tab === "forecast" && s.source === "market:shandong" && s.task !== "pv_day_ahead_reference") { change({ type: "task", task: "pv_day_ahead_reference" }); change({ type: "date", date: s.date }); } change({ type: "tab", tab }); }}
                        analyze={(id, name, plan) => {
                          if (s.task !== plan.task) change({ type: "task", task: plan.task });
                          change({ type: "record", record: plan.record_id, model: plan.model_id, date: plan.date });
                          setBusinessObject({ source:s.source,date:plan.date,scope: `${s.source}:${plan.date}`, id, name,task:plan.task,model:plan.model_id,record:plan.record_id });
                          setAnswer("");setAnswerVersion("");setAnalysisEvidence({citations:[],tools:[],notice:""});
                          setQuestion(`请分析${name}，按该业务对象保存的预测、参数、实际观测与处理证据说明结果和下一步核对事项。`);
                          change({ type: "tab", tab: "agent" });
                        }}
                      />}
                      {s.tab==='intraday'&&<IntradayTracking key={s.date} date={s.date} theme={theme} analyze={result=>{setBusinessObject({source:result.source_key,date:result.date,scope:`${result.source_key}:${result.date}`,id:result.id,name:result.name,task:result.task,model:result.model_id,record:result.baseline_id,kind:'intraday',baselineName:result.baseline_name,modelName:result.model_name,cutoff:result.cutoff});setDataEvidenceScope(null);setAnswer('');setAnalysisEvidence({citations:[],tools:[],notice:''});setQuestion('请核对本次日内修订相对日前基线的变化，说明输入已知截止、新增观测、未来时段处理，以及可核对的依据和信息缺口。');change({type:'restore',selection:{...s,slot:null,tab:'agent'}});}}/>}
                      {s.tab === "forecast" && (
                        <div className="forecast-presentation">
                          <AutomaticPrediction compact/>
                          <PredictionReadiness mode={s.mode} until={s.until} record={s.record} date={s.date} prepare={()=>change({type:"tab",tab:"plan"})}/>
                          <div className="research-filters"><button type="button" onClick={()=>askPrediction('请分析当前保存预测的覆盖、输入范围与重点时段，结合已知数据和资料逐条列出依据；未来实际值未到时明确标缺。')}>分析当前预测与依据</button></div>
                          <ResearchOutcome date={c.date} task={c.source.task_name} unit={c.source.unit} model={selectedModel?.name||""} record={c.records.find(r=>r.id===s.record)?.name||""} points={c.points} selectedSlot={s.slot} select={slot=>{setForecastView("curves");change({type:"slot",slot});}} review={()=>{setReviewView("prediction");change({type:"tab",tab:"review"});}}/>
                          <div className="forecast-display-actions"><span>查看保存结果，或明确运行所选模型</span><button aria-expanded={runControlsOpen} onClick={()=>setRunControlsOpen(v=>!v)}>{runControlsOpen?'收起运行与记录':'运行与记录设置'}</button></div><section hidden={!runControlsOpen} className="forecast-runbar" aria-label="运行与查看预测">

                            <div className="research-filters">
                              <label>
                                已保存预测
                                <BoundedSelect
                                  aria-label="预测记录"
                                  value={s.record}
                                  onChange={(e) => {
                                    const r = c.records.find(
                                      (r) => r.id === e.target.value,
                                    );
                                    if (r)
                                      change({
                                        type: "record",
                                        record: r.id,
                                        model: r.model_id,
                                        date: r.date,
                                      });
                                  }}
                                >
                                  <option value="">
                                    选择记录，或运行当前模型
                                  </option>
                                  {c.records.map((r) => (
                                    <option key={r.id} value={r.id}>
                                      {businessText(r.name)}
                                    </option>
                                  ))}
                                </BoundedSelect>
                              </label>
                              <label>
                                实际值来源
                                <select
                                  value={s.basis}
                                  onChange={(e) =>
                                    change({
                                      type: "basis",
                                      basis: e.target
                                        .value as Selection["basis"],
                                    })
                                  }
                                >
                                  <option value="latest">最新已核对观测</option>
                                  {c.capabilities?.snapshot_actual && (
                                    <option value="snapshot">
                                      预测保存快照
                                    </option>
                                  )}
                                </select>
                              </label>
                              <label>
                                操作人
                                <input
                                  value={actor}
                                  onChange={(e) => setActor(e.target.value)}
                                  placeholder="填写姓名"
                                />
                              </label>
                              <button
                                className="primary-button"
                                disabled={
                                  !!busy ||
                                  !selectedModel?.can_predict ||
                                  !actor.trim()
                                }
                                onClick={() =>
                                  void act(
                                    "predict",
                                    {},
                                    "当前范围的预测已保存",
                                  )
                                }
                              >
                                运行所选模型
                              </button>
                              {s.source === "market:shandong" && s.task === "pv_day_ahead_reference" && (
                                <button disabled={!s.record} onClick={() => { sessionStorage.removeItem(`cecep-business-plan:${s.source}:${s.date}`); change({ type: "tab", tab: "plan" }); }}>用当前预测形成研究方案</button>
                              )}
                            </div>
                            {!selectedModel?.can_predict && (
                              <p className="research-help">
                                {businessText(
                                  selectedModel?.scope_label ||
                                    "当前任务尚无可运行模型，请选择已有可执行版本并核对日期资格。",
                                )}
                              </p>
                            )}
                            {c.source.domain === "market" && <p className="forecast-run-note">历史数据自动检查与按需推理 · 覆盖至 {c.metadata?.date_end||c.date} · 未接场站实时输入。{selectedModel?.trained?"当前为已训练模型":"当前为参考基线"}；运行后保存新预测，页面自动检查已有结果。</p>}
                          </section><nav className="workspace-section-tabs" aria-label="预测结果内容">{[['curves','曲线与时段'],['contract','输入因素与输出'],['daily','同日六任务对照'],['explanation','影响解释与误差']].map(([id,name])=><button type="button" key={id} aria-current={forecastView===id?'page':undefined} onClick={()=>setForecastView(id)}>{name}</button>)}</nav>{forecastView==='contract'&&c.source.domain!=='market'&&<Panel title="当前来源的输入输出"><p>此来源为隔离演示或待接入资料；不借用区域模型的训练合同。</p></Panel>}
                          {forecastView==='curves'&&c.source.domain==='market'&&<div className="factor-entry"><span><strong>天气因素尚未接入</strong> · 当前输出使用已有模型的历史数据特征。</span><button onClick={()=>setForecastView('contract')}>查看输入因素与输出关系</button><button disabled={!s.record} onClick={()=>setForecastView('explanation')}>查看已有影响解释</button></div>}
                          {forecastView==='curves'&&<p className={'forecast-coverage-note '+(c.points.some(p=>p.predicted!==null)?'research-help':'research-qualification')} role="status">{c.points.some(p=>p.predicted!==null)?`本模型已显示 ${c.points.filter(p=>p.predicted!==null).length} 个预测点，当前可见实际值 ${c.points.filter(p=>p.actual!==null).length} 点。实线为预测，虚线为实际；可点击图例单独查看。`:'当前所选模型和日期没有可见保存预测，下面的实际曲线不能当作预测。请运行所选模型，或在“已保存预测”中明确选择其他记录。'}</p>}
                          {forecastView==='curves'&&(<Panel className="forecast-main-chart"
                            title="预测与实际值"
                            subtitle={`${c.date} · ${businessText(selectedModel?.name || "未选模型")} · ${c.metrics.n} 个配对时段`}
                          >
                            {c.source.domain==="market"&&c.source.task.startsWith("pv_")?<FullForecastReference embedded date={c.date} sourceHash={c.metadata?.source_hash} mode={s.mode} until={s.until} points={c.points} theme={theme}/>:chart()}
                            <div className="research-filters">
                              <label>
                                选中时段
                                <BoundedSelect
                                  aria-label="选中时段"
                                  value={s.slot ?? ""}
                                  onChange={(e) =>
                                    change({
                                      type: "slot",
                                      slot: Number(e.target.value),
                                    })
                                  }
                                >
                                  <option value="">选择时段</option>
                                  {c.points.map((p) => (
                                    <option key={p.slot} value={p.slot}>
                                      {time(p.start)}
                                    </option>
                                  ))}
                                </BoundedSelect>
                              </label>
                              <button
                                onClick={() => { setSourceFieldGroup(c.source.task.includes('price')||c.source.task.includes('spread')?'price':'renewable');change({type:'tab',tab:'raw'}); }}
                              >
                                查看原始数据
                              </button>
                              <button
                                onClick={() =>
                                  { sessionStorage.removeItem(`cecep-business-plan:${s.source}:${s.date}`); change({ type: "tab", tab: "review" }); }
                                }
                              >
                                {c.source.task==="pv_day_ahead_reference"?"复盘当前预测对应方案":"查看同日业务复盘"}
                              </button>
                              {c.record_id && (
                                <a
                                  className="button"
                                  href={
                                    "/api/v1/workspace/export?" +
                                    new URLSearchParams({
                                      source_key: s.source,
                                      task_id: s.task,
                                      trading_date: s.date,
                                      model_id: s.model,
                                      record_id: s.record,
                                      mode: s.mode,
                                      until: s.until,
                                      basis: s.basis,
                                      expected_version: c.context_version,
                                    })
                                  }
                                >
                                  导出当前预测与实际值
                                </a>
                              )}
                            </div>
                          </Panel>)}
                          {forecastView==='curves'&&<Panel className="forecast-values-panel" title="逐时段模型预测与实际值" subtitle="与主图使用同一保存记录。日前小时价在该小时内对齐展示，不增加独立观测条数；原始空格在运行数据页保留。"><DataTable points={c.points} unit={c.source.unit} slot={s.slot} choose={slot=>change({type:'slot',slot})}/></Panel>}
                          {forecastView==='daily'&&(c.source.domain==="market"&&<DailyForecasts source={s.source} date={c.date} mode={s.mode} until={s.until} revision={String(revision)+":"+s.record} open={t=>{setForecastView("curves");change({type:"task",task:t.task});if(t.record_id&&t.model_id)change({type:"record",record:t.record_id,model:t.model_id,date:c.date});else change({type:"date",date:c.date});change({type:"tab",tab:"forecast"});document.querySelector('.energy-scroll')?.scrollTo({top:0});}}/>)}
                          {forecastView==='curves'&&(<Panel className="forecast-price-panel" title="同一范围的电价观察">
                            {chart("price")}
                          </Panel>)}
                          {forecastView==='explanation'&&(c.record_id && (
                            <PredictionDetails
                              theme={theme}
                              source={s.source}
                              task={s.task}
                              date={s.date}
                              model={s.model}
                              record={s.record}
                              revision={revision}
                            />
                          ))}
                          {forecastView==='contract'&&(c.source.domain==="market"&&s.model&&<><InputFactorView model={s.model} record={s.record} date={s.date} slot={s.slot??0}/><FullModelContract record={s.record} model={s.model} date={c.date} sourceHash={c.metadata?.source_hash} slot={s.slot??0}/></>)}
                        </div>
                      )}
                      {s.tab === "learning" && (
                        <>
                          <Panel title="发起训练">
                            {note("训练依据")}
                            <div className="research-filters">
                              <label>
                                正则强度
                                <BoundedSelect
                                  value={alpha}
                                  onChange={(e) =>
                                    setAlpha(Number(e.target.value))
                                  }
                                >
                                  {[0.1, 1, 10, 100].map((v) => (
                                    <option key={v}>{v}</option>
                                  ))}
                                </BoundedSelect>
                              </label>
                              <button
                                className="primary-button"
                                disabled={
                                  !!busy ||
                                  !c.source.can_train ||
                                  !actor.trim() ||
                                  !reason.trim()
                                }
                                onClick={() =>
                                  void act(
                                    "train",
                                    { alpha, key: requestKey() },
                                    "训练已提交，可在运行监测查看实际进展",
                                  )
                                }
                              >
                                提交当前范围训练
                              </button>
                            </div>
                            {!c.source.can_train && (
                              <p className="research-help">
                                当前数据范围没有已批准的正式训练协议。可以核对既有模型与预测记录，不使用其他来源的训练流程代替。
                              </p>
                            )}
                          </Panel>
                          {c.source.domain === "market" && <OptimizationTraining
                            key={s.task}
                            task={s.task}
                            revision={revision}
                            canSubmit={!busy && !!actor.trim() && !!reason.trim() && c.source.can_train}
                            submit={(parameters) => void act("train", parameters, "优化候选训练已提交，请在运行监测核对实际完成情况")}
                            monitor={() => change({ type: "tab", tab: "monitor" })}
                          />}
                          {c.source.task.startsWith("pv_") && (
                            <Panel
                              title="训练期出力约束修正"
                              subtitle="复用所选线性模型的真实权重，只用训练期分布估计输出边界；源标签保持不变，不记作新权重训练。"
                            >
                              {note("修正依据")}
                              <button
                                disabled={
                                  !!busy ||
                                  !canGuardPower ||
                                  !actor.trim() ||
                                  !reason.trim()
                                }
                                onClick={() =>
                                  void act(
                                    "guard_power",
                                    {},
                                    "约束修正版本已保存，请运行该版本生成新的预测记录",
                                  )
                                }
                              >
                                为所选版本建立出力约束
                              </button>
                              {selectedModel?.trained && !canGuardPower && <p className="research-help">所选模型不适用线性模型出力约束，请使用它自己的受控训练方案生成新版本。</p>}
                            </Panel>
                          )}
                          <Panel title="当前范围的模型">
                            <ModelTable
                              models={c.models}
                              select={(model) => {
                                change({ type: "model", model });
                                change({ type: "tab", tab: "forecast" });
                              }}
                            />
                          </Panel>
                        </>
                      )}
                      {s.tab === "compare" && (
                        <>
                          <Panel title="同口径评估">
                            <div className="research-filters">
                              {c.source.domain === "market" && (
                                <label>
                                  评估范围
                                  <select
                                    aria-label="评估范围"
                                    value={s.window}
                                    onChange={(e) =>
                                      change({
                                        type: "window",
                                        window: e.target
                                          .value as Selection["window"],
                                      })
                                    }
                                  >
                                    <option value="tune">调参窗口</option>
                                    <option value="promotion">
                                      提升评估窗口
                                    </option>
                                    <option value="final_audit">
                                      已完成的最终评估
                                    </option>
                                  </select>
                                </label>
                              )}
                            </div>
                            <p className="research-help">
                              {businessText(
                                c.comparison_notice || "尚无可比记录",
                              )}
                            </p>
                            <div className="table-wrap">
                              <BusinessTable>
                                <thead>
                                  <tr>
                                    <th>模型或记录</th>
                                    <th>平均绝对误差</th>
                                    <th>均方根误差</th>
                                    <th>平均偏差</th>
                                    <th>共同样本</th>
                                    {c.source.task.includes("spread") && (
                                      <>
                                        <th>方向命中率</th>
                                        <th>各方向平均命中率</th>
                                      </>
                                    )}
                                    {c.source.task.startsWith("pv_") && (
                                      <th>正出力时段误差 / MW</th>
                                    )}
                                  </tr>
                                </thead>
                                <tbody>
                                  {c.comparison.map((r) => (
                                    <tr key={r.id}>
                                      <td>{businessText(r.name)}</td>
                                      <td>
                                        {fmt(r.score.mae, 3)} {c.source.unit}
                                      </td>
                                      <td>
                                        {fmt(r.score.rmse, 3)} {c.source.unit}
                                      </td>
                                      <td>
                                        {fmt(r.score.mbe, 3)} {c.source.unit}
                                      </td>
                                      <td>{r.n}</td>
                                      {c.source.task.includes("spread") && (
                                        <>
                                          <td>
                                            {r.score.direction_accuracy ===
                                            undefined
                                              ? "—"
                                              : fmt(
                                                  r.score.direction_accuracy *
                                                    100,
                                                  1,
                                                ) + "%"}
                                          </td>
                                          <td>
                                            {r.score
                                              .balanced_direction_accuracy ===
                                            undefined
                                              ? "—"
                                              : fmt(
                                                  r.score
                                                    .balanced_direction_accuracy *
                                                    100,
                                                  1,
                                                ) + "%"}
                                          </td>
                                        </>
                                      )}
                                      {c.source.task.startsWith("pv_") && (
                                        <td>
                                          {fmt(r.score.positive_output?.mae, 3)}{" "}
                                          · {r.score.positive_output?.n ?? 0}{" "}
                                          时段
                                        </td>
                                      )}
                                    </tr>
                                  ))}
                                </tbody>
                              </BusinessTable>
                            </div>
                          </Panel>
                        </>
                      )}
                      {s.tab === "compare" && c.source.domain === "market" && (
                        <OptimizationEvidence
                          key={s.task}
                          task={s.task}
                          date={s.date}
                          revision={revision}
                          theme={theme}
                        />
                      )}
                      {s.tab === "analytics" && (
                        <HistoryAnalysis
                          selection={s}
                          revision={`${revision}:${c.context_version}`}
                          contextVersion={c.context_version}
                          theme={theme}
                        />
                      )}
                      {s.tab === "rsi" && (
                        <>
                          <div className="research-two-grid">
                            <Panel
                              title="选择需要复核的时段"
                              subtitle="偏差统一为预测减实际。没有实际值的时段不能保存复核。"
                            >
                              <div className="unified-case-list">
                                {c.cases
                                  .slice(casePage * 6, casePage * 6 + 6)
                                  .map((x) => (
                                    <button
                                      key={x.id}
                                      aria-pressed={selectedCase?.id === x.id}
                                      className={
                                        selectedCase?.id === x.id
                                          ? "is-selected"
                                          : ""
                                      }
                                      onClick={() =>
                                        change({ type: "slot", slot: x.slot })
                                      }
                                    >
                                      <strong>
                                        {time(x.start)} · {fmt(x.error, 2)}{" "}
                                        {c.source.unit}
                                      </strong>
                                      <span>
                                        {x.feedback_id
                                          ? "已保存复核"
                                          : "待复核"}
                                      </span>
                                    </button>
                                  ))}
                              </div>
                              <div className="research-filters">
                                <button
                                  disabled={!casePage}
                                  onClick={() => setCasePage((v) => v - 1)}
                                >
                                  上一页
                                </button>
                                <span>{c.cases.length} 个可核对时段</span>
                                <button
                                  disabled={
                                    (casePage + 1) * 6 >= c.cases.length
                                  }
                                  onClick={() => setCasePage((v) => v + 1)}
                                >
                                  下一页
                                </button>
                              </div>
                            </Panel>
                            <Panel title="填写复核意见">
                              {selectedCase ? (
                                <>
                                  <p>
                                    {c.date} {time(selectedCase.start)} · 预测{" "}
                                    {fmt(selectedCase.predicted, 3)} / 实际{" "}
                                    {fmt(selectedCase.actual, 3)}{" "}
                                    {c.source.unit}
                                  </p>
                                  {note("复核依据")}
                                  <label className="unified-confirm">
                                    <input
                                      type="checkbox"
                                      checked={hasConfirmed}
                                      onChange={(e) =>
                                        setConfirmedKey(
                                          e.target.checked
                                            ? reasonKey + ":" + actor
                                            : "",
                                        )
                                      }
                                    />
                                    已核对所选来源、日期、模型和时段的实际值
                                  </label>
                                  <button
                                    className="primary-button"
                                    disabled={
                                      !!busy ||
                                      !actor.trim() ||
                                      !reason.trim() ||
                                      !hasConfirmed
                                    }
                                    onClick={() =>
                                      void act(
                                        "feedback",
                                        {
                                          confirmed: true,
                                          case_id: selectedCase.id,
                                          slot: selectedCase.slot,
                                        },
                                        "复核意见已保存并绑定当前来源、日期和预测",
                                      )
                                    }
                                  >
                                    确认并保存复核
                                  </button>
                                  {selectedCase.feedback_id && selectedCase.state === "confirmed" && <div className="research-filters">
                                    <button
                                      disabled={!!busy || !hasConfirmed || !actor.trim() || !reason.trim()}
                                      onClick={() => void act("ingest_case", { confirmed: true, feedback_id: selectedCase.feedback_id, case_id: selectedCase.id, slot: selectedCase.slot }, "已将确认复核沉淀为当前来源与任务的业务案例")}
                                    >沉淀为业务案例</button>
                                    <p className="research-help">新确认意见会自动沉淀；已有意见可补充收录，需与当前观测一致。</p>
                                  </div>}
                                  {c.source.domain === "market" &&
                                    selectedCase.feedback_id && (
                                      <div className="research-filters">
                                        <button
                                          disabled={
                                            !!busy ||
                                            selectedCase.state !== "submitted"
                                          }
                                          onClick={() =>
                                            void act(
                                              "confirm",
                                              {
                                                feedback_id:
                                                  selectedCase.feedback_id,
                                              },
                                              "复核已确认",
                                            )
                                          }
                                        >
                                          确认复核
                                        </button>
                                        {usesOptimizationRecipe ? <p className="research-help">所选候选沿用已冻结的优化流程重训，不使用线性模型正则参数，也不会把意见改成新标签。</p> : <label>
                                          重训正则强度
                                          <BoundedSelect
                                            aria-label="重训正则强度"
                                            value={selectedRetrainAlpha}
                                            onChange={(e) =>
                                              setRetrainAlpha(
                                                Number(e.target.value),
                                              )
                                            }
                                          >
                                            {[0.1, 1, 10, 100]
                                              .filter(
                                                (v) =>
                                                  v !== selectedModel?.alpha,
                                              )
                                              .map((v) => (
                                                <option key={v} value={v}>
                                                  {v}
                                                </option>
                                              ))}
                                          </BoundedSelect>
                                        </label>}
                                        <button
                                          disabled={
                                            !!busy ||
                                            selectedCase.state !== "confirmed"
                                          }
                                          onClick={() =>
                                            void act(
                                              "proposal",
                                              {
                                                feedback_id:
                                                  selectedCase.feedback_id,
                                                alpha: usesOptimizationRecipe ? 1 : selectedRetrainAlpha,
                                                key: requestKey(),
                                              },
                                              "已按复核提案提交重训",
                                            )
                                          }
                                        >
                                          {usesOptimizationRecipe ? "复核后重跑冻结方案" : "提交受控重训"}
                                        </button>
                                      </div>
                                    )}
                                </>
                              ) : (
                                <p className="research-empty">
                                  请选择一个有实际值的时段。所选时段没有可复核记录时，不自动替换为其他时段。
                                </p>
                              )}
                            </Panel>
                          </div>
                          <ReviewHistory
                            key={
                              s.source +
                              ":" +
                              s.date +
                              ":" +
                              s.mode +
                              ":" +
                              s.until
                            }
                            source={s.source}
                            task={s.task}
                            date={s.date}
                            mode={s.mode}
                            until={s.until}
                            revision={revision}
                          />
                          <Panel
                            title="模型审批与回滚"
                            subtitle={
                              c.source.source_mode === "synthetic"
                                ? "当前为演示注册状态变更，不代表生产效果验收。"
                                : "审批依照固定评估规则执行，研究版本不等于生产发布。"
                            }
                          >
                            {note("审批依据", true)}
                            {c.source.domain === "market" && (
                              <button
                                disabled={
                                  !!busy ||
                                  !selectedModel?.trained ||
                                  !actor.trim() ||
                                  !approvalReason.trim()
                                }
                                onClick={() =>
                                  void act(
                                    "shadow",
                                    {},
                                    "已保留为研究观察版本，未替换研究主版本",
                                  )
                                }
                              >
                                保留为观察版本
                              </button>
                            )}
                            <div className="research-filters">
                              <button
                                disabled={
                                  !!busy ||
                                  !selectedModel?.can_approve ||
                                  !actor.trim() ||
                                  !approvalReason.trim()
                                }
                                className="primary-button"
                                onClick={() =>
                                  void act("approve", {}, "审批结果已保存")
                                }
                              >
                                审核所选模型
                              </button>
                              <button
                                disabled={
                                  !!busy ||
                                  !selectedModel?.can_rollback ||
                                  !actor.trim() ||
                                  !approvalReason.trim()
                                }
                                onClick={() =>
                                  void act("rollback", {}, "回滚结果已保存")
                                }
                              >
                                回滚所选版本
                              </button>
                              {c.source.domain === "market" && (
                                <button
                                  disabled={
                                    !!busy ||
                                    !selectedModel ||
                                    !actor.trim() ||
                                    !approvalReason.trim()
                                  }
                                  onClick={() =>
                                    void act("reject", {}, "所选研究候选已拒绝")
                                  }
                                >
                                  拒绝所选候选
                                </button>
                              )}
                            </div>
                            {c.source.domain === "market" && (
                              <div className="research-final-review">
                                <h3>一次性最终评估</h3>
                                <p className="research-help">
                                  冻结一个研究候选后才可使用最终窗口；启封失败也会消耗资格，更换数据文件不能重置。已完成的结果可在评估对比查看。
                                </p>
                                <label className="unified-confirm">
                                  <input
                                    type="checkbox"
                                    checked={auditConfirmedKey === scopeKey}
                                    onChange={(e) =>
                                      setAuditConfirmedKey(
                                        e.target.checked ? scopeKey : "",
                                      )
                                    }
                                  />
                                  已确认冻结所选版本并使用一次性最终评估资格
                                </label>
                                <button
                                  disabled={
                                    !!busy ||
                                    !selectedModel?.can_final_audit ||
                                    auditConfirmedKey !== scopeKey ||
                                    !actor.trim() ||
                                    !approvalReason.trim()
                                  }
                                  onClick={() =>
                                    void act(
                                      "final_audit",
                                      { confirmed: true },
                                      "最终评估结果已保存",
                                    )
                                  }
                                >
                                  冻结所选版本并执行最终评估
                                </button>
                              </div>
                            )}
                            <ModelTable
                              models={c.models}
                              select={(model) =>
                                change({ type: "model", model })
                              }
                            />
                          </Panel>
                        </>
                      )}
                      {s.tab === "monitor" && (
                        <>
                          <AutomaticPrediction/>
                          <Panel title="当前范围的任务">
                            {c.jobs.length > 0 && note("任务操作依据")}
                            <div className="table-wrap">
                              <BusinessTable>
                                <thead>
                                  <tr>
                                    <th>任务</th>
                                    <th>状态</th>
                                    <th>说明</th>
                                    <th>提交时间</th>
                                    <th>操作</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {c.jobs.map((j) => (
                                    <tr key={j.id}>
                                      <td>{j.display_name}</td>
                                      <td>{stateLabel(j.state)}</td>
                                      <td>
                                        {businessText(
                                          j.detail.stage ||
                                            j.detail.error ||
                                            "结果已保存",
                                        )}
                                      </td>
                                      <td>{stamp(j.created_at)}</td>
                                      <td>
                                        {[
                                          "queued",
                                          "running",
                                          "cancel_requested",
                                        ].includes(j.state) ? (
                                          <button
                                            disabled={
                                              !!busy ||
                                              j.state === "cancel_requested" ||
                                              !actor.trim() ||
                                              !reason.trim()
                                            }
                                            onClick={() =>
                                              void act(
                                                "cancel",
                                                { job_id: j.id },
                                                "已提交取消请求，请以任务实际退出状态为准",
                                              )
                                            }
                                          >
                                            取消任务
                                          </button>
                                        ) : [
                                            "failed",
                                            "cancelled",
                                            "interrupted",
                                            "unknown_exit",
                                          ].includes(j.state) ? (
                                          <button
                                            disabled={
                                              !!busy ||
                                              !actor.trim() ||
                                              !reason.trim()
                                            }
                                            onClick={() =>
                                              void act(
                                                "retry",
                                                {
                                                  job_id: j.id,
                                                  key: requestKey(),
                                                },
                                                "已创建重试任务",
                                              )
                                            }
                                          >
                                            重试任务
                                          </button>
                                        ) : (
                                          "已完成"
                                        )}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </BusinessTable>
                            </div>
                            {!c.jobs.length && (
                              <p className="research-help">
                                当前范围暂无后台训练任务；预测与人工操作记录在下方显示。
                              </p>
                            )}
                          </Panel>
                          <Panel title="当前范围的业务记录">{activity}</Panel>
                        </>
                      )}
                      {s.tab === "flow" && (
                        <>
                          <Panel title="当前范围的数据链路">
                            <div className="unified-flow">
                              {c.flow.map((x, i) => (
                                <div className="unified-flow-step" key={x.name}>
                                  <strong>{x.name}</strong>
                                  <span className="badge info">
                                    {stateLabel(x.state)}
                                  </span>
                                  <p>{x.detail}</p>
                                  {i < c.flow.length - 1 && (
                                    <ArrowRight size={16} />
                                  )}
                                </div>
                              ))}
                            </div>
                          </Panel>
                          <Panel title="来源、模型与记录归属">
                            {c.related?.map((x) => (
                              <button
                                key={x.name}
                                onClick={() => {
                                  change({
                                    type: "record",
                                    record: x.record,
                                    model: x.model,
                                    date: x.date,
                                  });
                                  change({ type: "slot", slot: x.slot });
                                  change({ type: "tab", tab: x.tab });
                                }}
                              >
                                {x.name} · {x.date}
                              </button>
                            ))}
                            <dl className="research-facts">
                              <div>
                                <dt>数据范围</dt>
                                <dd>{c.source.name}</dd>
                              </div>
                              <div>
                                <dt>业务任务</dt>
                                <dd>{c.source.task_name}</dd>
                              </div>
                              <div>
                                <dt>目标日期</dt>
                                <dd>{c.date}</dd>
                              </div>
                              <div>
                                <dt>所选模型</dt>
                                <dd>
                                  {businessText(
                                    selectedModel?.name || "未选择",
                                  )}
                                </dd>
                              </div>
                              <div>
                                <dt>当前预测</dt>
                                <dd>
                                  {businessText(
                                    c.records.find((r) => r.id === s.record)
                                      ?.name || "当前选择尚无保存预测",
                                  )}
                                </dd>
                              </div>
                            </dl>
                            <p className="research-help">
                              模型和预测必须属于所选来源与任务。切换范围会清除不适用的选择，旧结果保留在原范围中。
                            </p>
                          </Panel>
                        </>
                      )}

                      {s.tab === "agent" && (
                        <>
                        <Panel
                          title={businessObject?.scope===`${s.source}:${s.date}`?"分析所选保存对象":"分析当前预测范围"}
                          subtitle={analysisLabel(
                            c.capabilities?.analysis_mode,
                          )}
                        >
                          <p>
                            {activeBusinessObject?`${objectSourceName} · ${activeBusinessObject.date} · ${taskLabel(activeBusinessObject.task)}`:`${c.source.name} · ${c.date} · ${c.source.task_name}`}
                          </p>
                          {!businessObject&&dataEvidenceScope?.scope===dataEvidenceKey&&<p className="business-object-notice">本次供需分析范围：{dataEvidenceScope.label}。将随请求和证据一起保存。</p>}
                          {businessObject?.scope === `${s.source}:${s.date}` && <p className="business-object-notice">本次围绕：{businessText(businessObject.name)}。分析沿用该对象保存的参数和快照。<button onClick={() => {setBusinessObject(null);setAnswer("");setQuestion("请核对当前保存预测与源观测的差异，列出可追溯证据和待核问题。");}}>改为当前预测分析</button></p>}
                          <p className="research-help">{businessObject?.scope===`${s.source}:${s.date}`?"使用该对象的原参数、关联预测及观测快照，不使用当前未保存的表单输入。":s.slot !== null ? `重点时段：${c.points.find((p) => p.slot === s.slot) ? time(c.points.find((p) => p.slot === s.slot)!.start) : "当前范围无此时段"}。分析同时保留当日背景。` : "当前分析当日范围；可在首页选择一个时段后继续。"}</p>
                          <label className="unified-question">
                            业务问题
                            <textarea
                              value={question}
                              maxLength={2000}
                              onChange={(e) => setQuestion(e.target.value)}
                              rows={3}
                            />
                          </label>
                          <div className="rag-policy-scope"><label>政策地区（可选）<input aria-label="政策地区" value={policyRegion} maxLength={100} placeholder="未填写时查询通用参考资料" onChange={e=>{setPolicyRegion(e.target.value);setAnswer('');}}/></label><label>业务品种（可选）<input aria-label="政策业务品种" value={policyMarket} maxLength={100} placeholder="例如：现货；填写不代表已核验资格" onChange={e=>{setPolicyMarket(e.target.value);setAnswer('');}}/></label></div>
                          <p className="research-help">数据来源和政策适用范围分别核对。选择政策范围用于查找依据，不会把公开研究数据变成正式场站资料。</p>
                          <label>
                            操作人
                            <input
                              value={actor}
                              onChange={(e) => setActor(e.target.value)}
                            />
                          </label>
                          <button
                            className="primary-button"
                            disabled={
                              !!busy || !question.trim() || !actor.trim()
                            }
                            onClick={() =>
                              void act("analyze", activeBusinessObject || s.slot === null ? {} : { slot: s.slot }, "分析结果已保存")
                            }
                          >
                            {businessObject?.scope===`${s.source}:${s.date}`?"分析这个保存对象":"分析当前预测与证据"}
                          </button>
                          {answer && !analysisEvidence.bundle && (
                            <div className="learning-answer" aria-label="分析结论与依据">{answerVersion===c.context_version?(answerSections.length?answerSections.map((section,i)=><section key={i}><h3>{businessText(section.title)}</h3>{section.paragraphs.map((text,j)=><p key={j}>{businessText(text)}</p>)}</section>):answer.split(/\n\n+/).map((part,i)=><p key={i}>{businessText(part)}</p>)):<p>当前数据已更新，请重新分析；原分析记录已保留。</p>}</div>
                          )}
                        </Panel>
                        <AgentEvidence
                          key={[s.source, s.task, s.date, s.mode, s.until, s.basis].join(":")}
                          selection={s}
                          revision={`${revision}:${c.context_version}`}
                          citations={analysisEvidence.citations}
                          tools={analysisEvidence.tools}
                          notice={analysisEvidence.notice}
                          bundle={analysisEvidence.bundle}
                          openData={openEvidenceData}
                          openSnapshot={item=>setSnapshotEvidence({item,versionMismatch:false})}
                          claimPage={evidencePage}
                          setClaimPage={setEvidencePage}
                          theme={theme}
                          showAnalysis={!!answer && (!!analysisEvidence.bundle || answerVersion === c.context_version)}
                          showCases={!activeBusinessObject}
                        />
                        </>
                      )}
                    </>
                  )}
                  <footer className="energy-footer">
                    当前范围：{c.source.name} · {c.date} · {activeBusinessObject?businessText(activeBusinessObject.name):s.tab==="intraday"?"日前基线与日内修订":s.tab==="overview"?"当日六任务与研究进展":["plan", "settlement", "review"].includes(s.tab) ? "方案与结算保存范围" : c.source.task_name}{" "}
                    · 检查时间 {stamp(c.checked_at)}
                  </footer>
                </>
              )}
            </>
          ))}
        </div>
      </main>
    </div>
  );
}
function DataTable({
  points,
  unit,
  slot,
  choose,
}: {
  points: Point[];
  unit: string;
  slot: number | null;
  choose: (slot: number) => void;
}) {
  return (
    <div className="table-wrap">
      <BusinessTable>
        <thead>
          <tr>
            <th>时段</th>
            <th>实际值 / {unit}</th>
            <th>模型预测 / {unit}</th>
            <th>历史日前小时价 / 元/MWh</th>
            <th>历史实时价 / 元/MWh</th>
            <th>实际值状态</th>
          </tr>
        </thead>
        <tbody>
          {points.map((p) => (
            <tr key={p.slot} className={slot === p.slot ? "selected-row" : ""}>
              <td>
                <button onClick={() => choose(p.slot)}>{time(p.start)}</button>
              </td>
              <td>{fmt(p.actual, 3)}</td>
              <td>{fmt(p.predicted, 3)}</td>
              <td>{p.da_price===null?(p.da_price_status==="not_revealed"?"该小时尚未揭示":"该小时价格缺失"):fmt(p.da_price,2)}</td>
              <td>{fmt(p.rt_price, 2)}</td>
              <td>{stateLabel(p.quality)}</td>
            </tr>
          ))}
        </tbody>
      </BusinessTable>
    </div>
  );
}
function ModelTable({
  models,
  select,
}: {
  models: Model[];
  select: (id: string) => void;
}) {
  return (
    <div className="table-wrap">
      <BusinessTable>
        <thead>
          <tr>
            <th>模型版本</th>
            <th>状态</th>
            <th>能力说明</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {models.map((m) => (
            <tr key={m.id}>
              <td>{businessText(m.name)}</td>
              <td>{stateLabel(m.state)}</td>
              <td>
                {m.trained ? "已有真实训练记录" : businessText(m.scope_label)} ·{" "}
                {m.can_predict ? "可运行预测" : "已有参考记录"}
              </td>
              <td>
                <button onClick={() => select(m.id)}>选择此模型</button>
              </td>
            </tr>
          ))}
        </tbody>
      </BusinessTable>
    </div>
  );
}


function HistoryAnalysis({
  selection: s,
  revision,
  theme,
  contextVersion,
}: {
  selection: Selection;
  revision: string;
  theme: Theme;
  contextVersion: string;
}) {
  const [days, setDays] = useState(14);
  const [linked, setLinked] = useState(false);
  const q = new URLSearchParams({
    source_key: s.source,
    task_id: s.task,
    trading_date: s.date,
    days: String(days),
    mode: s.mode,
    until: s.until,
    basis: s.basis,
    expected_version: contextVersion,
  });
  if (s.model) q.set("model_id", s.model);
  if (s.record) q.set("record_id", s.record);
  const r = useResource<{
    unit: string;
    notice: string;
    decomposition_available: boolean;
    points: {
      start: string;
      actual: number | null;
      trend: number | null;
      seasonal: number | null;
      residual: number | null;
    }[];
  }>("/api/v1/workspace/history?" + q, revision, 10000);
  const d = r.data;
  return (
    <>
      <Panel title="历史观察与分解">
        <label>
          历史范围
          <BoundedSelect
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
          >
            {[7, 14, 28].map((n) => (
              <option key={n} value={n}>
                最近 {n} 个交易日
              </option>
            ))}
          </BoundedSelect>
        </label>
        <Status loading={r.loading} error={r.error} />
        {d && (
          <>
            <label className="unified-confirm"><input type="checkbox" checked={linked} onChange={(event) => setLinked(event.target.checked)} />联动查看历史图表（悬浮与缩放）</label>
            <p className="research-help">每张图默认独立悬浮、缩放和切换图例；仅打开此开关后同步查看。历史范围用于选择本组数据，不改变其他页面。</p>
            <p className="research-help">{d.notice}</p>
            <div className="research-two-grid">
              {(
                [
                  { key: "actual", name: "历史实际值" },
                  { key: "trend", name: "日均趋势" },
                  ...(d.decomposition_available
                    ? [
                        { key: "seasonal", name: "同时段周期" },
                        { key: "residual", name: "剩余波动" },
                      ]
                    : []),
                ] as {
                  key: "actual" | "trend" | "seasonal" | "residual";
                  name: string;
                }[]
              ).map((f) => (
                <section key={f.key}>
                  <h3>{f.name}</h3>
                  <Chart
                    theme={theme}
                    compact
                    label={f.name}
                    group="unified-history"
                    linked={linked}
                    option={() => ({
                      ...baseOption(),
                      xAxis: {
                        ...baseOption().xAxis,
                        data: d.points.map((p) => stamp(p.start)),
                      },
                      yAxis: {
                        ...baseOption().yAxis,
                        name: d.unit,
                        scale: true,
                      },
                      dataZoom: [{ type: "inside" }],
                      series: [
                        {
                          name: f.name,
                          type: "line",
                          symbol: "none",
                          connectNulls: false,
                          data: d.points.map((p) => p[f.key]),
                        },
                      ],
                    })}
                  />
                </section>
              ))}
            </div>
          </>
        )}
      </Panel>
    </>
  );
}
