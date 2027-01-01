import { describe, expect, it } from "vitest";
import { deviceName } from "./mode";

describe("deviceName", () => {
  it("names common phones", () => {
    expect(deviceName("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148")).toBe("iPhone");
    expect(deviceName("Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36")).toBe("Pixel 9");
    expect(deviceName("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36")).toBe("Android phone");
    expect(deviceName("Mozilla/5.0 (Linux; Android 14; SM-S918B Build/UP1A) AppleWebKit/537.36")).toBe("SM-S918B");
    expect(deviceName("curl/8")).toBe("Phone");
  });
});
