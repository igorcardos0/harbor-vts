import { describe, expect, it } from "vitest";
import { describe as describeAlert, severityStyle } from "./alertInfo";

describe("describe (one line of numbers per alert type)", () => {
  it("collision risk shows CPA and TCPA", () => {
    expect(describeAlert("collision_risk", { cpa_nm: 0.123, tcpa_min: 4.25 })).toBe(
      "CPA 0.12 NM · TCPA 4.3 min",
    );
  });
  it("speed limit shows the speed and the limit", () => {
    expect(describeAlert("speed_limit", { sog_kn: 18.04, limit_kn: 10 })).toBe(
      "18.0 kn in a 10 kn zone",
    );
  });
  it("zone events show the zone name", () => {
    expect(describeAlert("zone_entry", { zone: "Área restrita" })).toBe("Área restrita");
  });
  it("AIS lost shows the silence in minutes", () => {
    expect(describeAlert("ais_lost", { silent_s: 245 })).toBe("silent for 4 min");
  });
  it("tolerates missing numbers instead of crashing", () => {
    expect(describeAlert("collision_risk", {})).toBe("CPA — NM · TCPA — min");
    expect(describeAlert("something_new", {})).toBe("");
  });
});

describe("severityStyle", () => {
  it("always has a word and a symbol, not only a colour", () => {
    for (const s of ["high", "medium", "info"]) {
      const style = severityStyle(s);
      expect(style.label).not.toBe("");
      expect(style.symbol).not.toBe("");
    }
  });
  it("falls back to info styling for an unknown severity", () => {
    expect(severityStyle("catastrophic").label).toBe("INFO");
  });
});
