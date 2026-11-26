import type { Evaluation } from "../types";

const LABELS: Record<string, string> = {
  PASS: "文件检查通过",
  WARN: "存在需复核问题",
  FAIL: "检查失败",
  NOT_EVALUATED: "未验证",
  NOT_APPLICABLE: "不适用",
};
export function QualityEvidence({ label, value }: { label: string; value?: Evaluation }) {
  const status = value?.method ? (value.status ?? "NOT_EVALUATED") : "NOT_EVALUATED";
  return (
    <div className="rounded border border-line-subtle p-3 text-xs">
      <strong>
        {label}：{LABELS[status] ?? "未验证"}
      </strong>
      <p className="mt-1 text-ink-3">
        {value?.method
          ? `${value.method} · ${value.metric_version ?? "版本未记录"}`
          : "历史分数未经实测验证"}{" "}
        · 视觉待人工复核
      </p>
      {value?.issues?.map((issue, index) => (
        <p key={index} className="mt-1">
          {issue}
        </p>
      ))}
      {value?.method && (
        <details className="mt-2">
          <summary>查看测量、阈值及输入哈希</summary>
          <pre className="overflow-auto whitespace-pre-wrap">
            {JSON.stringify(
              { metrics: value.metrics, thresholds: value.thresholds, inputs: value.input_sha256 },
              null,
              2,
            )}
          </pre>
        </details>
      )}
    </div>
  );
}
