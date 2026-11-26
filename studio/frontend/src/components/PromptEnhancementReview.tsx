import { useState } from "react";
import { Button, Textarea } from "./ui";

export interface PromptReview {
  original: string;
  candidate: string;
  reason: string;
  english?: string;
}

export function PromptEnhancementReview({ review, onApply, onDismiss }: {
  review: PromptReview;
  onApply: (candidate: string) => void;
  onDismiss: () => void;
}) {
  const [candidate, setCandidate] = useState(review.candidate);
  return (
    <section className="mt-3 rounded border border-line bg-surface-1 p-3" aria-label="提示词改写候选">
      <p className="text-sm font-semibold text-ink">已生成候选，尚未替换输入内容</p>
      <p className="mt-1 text-xs text-ink-3">{review.reason} 请检查颜色、眼镜、装备、风格及禁止项；可直接修改下方文字。</p>
      <Textarea aria-label="候选提示词" className="mt-2" rows={4} value={candidate} onChange={(e) => setCandidate(e.target.value)} />
      {review.english && candidate.trim() === review.candidate.trim() && (
        <div className="mt-2 text-xs text-ink-3">
          <p>本地生图将使用以下英文，请一起核对：</p>
          <p className="mt-1 whitespace-pre-wrap" aria-label="英文候选提示词">{review.english}</p>
        </div>
      )}
      <div className="mt-2 flex gap-2">
        <Button variant="primary" disabled={!candidate.trim() || (candidate.trim() === review.original.trim() && !review.english)} onClick={() => onApply(candidate.trim())}>采用此提示词</Button>
        <Button onClick={onDismiss}>保留原文</Button>
      </div>
    </section>
  );
}
