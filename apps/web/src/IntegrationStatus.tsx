import { useResource } from "./api";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
export default function IntegrationStatus() {
  const result = useResource<{ prediction: { status: string; tasks?: unknown[]; notice?: string }; training: { status: string; notice: string }; rsi: { status: string; notice: string } }>("/api/v1/integrations/capabilities");
  const d = result.data;
  return <Panel title="现有能力与预留边界"><Status loading={result.loading} error={result.error} />{d && <div className="business-readiness-grid"><section><h3>预测接口 · {d.prediction.status === "connected" ? "已连接" : "待核验"}</h3><p>{businessText(d.prediction.notice || "使用现有可执行模型与保存预测；接口可用不代表生产精度已经验收。")}</p></section><section><h3>精度训练 · {d.training.status === "reserved_not_connected" ? "预留未连接" : "待核对"}</h3><p>{businessText(d.training.notice)}</p></section><section><h3>模型反馈迭代 · {d.rsi.status === "reserved_not_connected" ? "预留未连接" : "待核对"}</h3><p>{businessText(d.rsi.notice)}</p></section></div>}</Panel>;
}
