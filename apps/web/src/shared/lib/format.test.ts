import { describe, expect, it } from "vitest";
import {
  formatAge,
  formatCourse,
  formatKnots,
  formatLat,
  formatLon,
  formatNm,
  formatPosition,
  formatUtc,
} from "./format";

describe("coordinates (degrees and decimal minutes)", () => {
  it("formats the Santos approach", () => {
    expect(formatPosition(-23.98123, -46.30012)).toBe("23°58.874'S 046°18.007'W");
  });
  it("uses the right hemisphere letters", () => {
    expect(formatLat(10.5)).toBe("10°30.000'N");
    expect(formatLon(10.5)).toBe("010°30.000'E");
    expect(formatLat(-10.5)).toBe("10°30.000'S");
  });
  it("pads degrees and minutes so columns line up", () => {
    expect(formatLon(-5.0083333)).toBe("005°00.500'W");
  });
  it("never prints 60 minutes", () => {
    expect(formatLat(12.99999999)).toBe("13°00.000'N");
  });
  it("handles the equator and the prime meridian", () => {
    expect(formatPosition(0, 0)).toBe("00°00.000'N 000°00.000'E");
  });
});

describe("units", () => {
  it("speed in knots, with a dash for unknown", () => {
    expect(formatKnots(11.24)).toBe("11.2 kn");
    expect(formatKnots(null)).toBe("—");
  });
  it("course is always three digits", () => {
    expect(formatCourse(5)).toBe("005°");
    expect(formatCourse(359.6)).toBe("360°");
    expect(formatCourse(undefined)).toBe("—");
  });
  it("distance in nautical miles (1 NM = 1852 m)", () => {
    expect(formatNm(1852)).toBe("1.00 NM");
    expect(formatNm(333.36)).toBe("0.18 NM");
  });
});

describe("time", () => {
  it("prints UTC", () => {
    expect(formatUtc(new Date("2026-12-09T11:32:11Z"))).toBe("11:32:11 UTC");
  });
  it("prints a relative age", () => {
    expect(formatAge(3)).toBe("3 s ago");
    expect(formatAge(150)).toBe("3 min ago");
    expect(formatAge(7200)).toBe("2 h ago");
    expect(formatAge(-1)).toBe("now");
  });
});
