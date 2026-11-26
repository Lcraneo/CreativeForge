import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { QualityEvidence } from "./QualityEvidence";

describe("quality evidence", () => {
  it("does not present historical high scores as measured quality", () => {
    const html = renderToStaticMarkup(<QualityEvidence label="像素" value={{ overall: 0.99 }} />);
    expect(html).toContain("未验证");
    expect(html).toContain("历史分数未经实测验证");
    expect(html).not.toContain("99%");
  });
  it("exposes measured values, thresholds and raw input hashes", () => {
    const html = renderToStaticMarkup(
      <QualityEvidence
        label="动画"
        value={{
          status: "WARN",
          method: "motion-qa",
          metric_version: "media-v1",
          metrics: { frozen_ratio: 0.4 },
          thresholds: { frozen_ratio_warn: 0.35 },
          input_sha256: ["test-hash"],
        }}
      />,
    );
    expect(html).toContain("存在需复核问题");
    expect(html).toContain("frozen_ratio_warn");
    expect(html).toContain("test-hash");
    expect(html).toContain("视觉待人工复核");
  });
});
