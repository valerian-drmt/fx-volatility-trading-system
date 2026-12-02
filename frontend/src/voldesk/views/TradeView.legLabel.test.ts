import { describe, expect, it } from "vitest";
import type { SubmittedLeg, SubmittedTrade } from "../../api/endpoints";
import { legBlotterLabel } from "./TradeView";

// Trade 108 on prod, 2026-12-02: a 6M call with its future hedge.
function leg(over: Partial<SubmittedLeg>): SubmittedLeg {
  return { leg_idx: 0, contract: null, contract_type: null, strike: null, side: "BUY", qty: 1, qty_filled: 0, state: "submitted", ...over };
}
function trade(legs: SubmittedLeg[], tenor: string, label: string): SubmittedTrade {
  return { id: 108, created_at: "2026-12-02T09:39:52Z", structure_type: "long call", product_label: label, reference_tenor: tenor, legs } as unknown as SubmittedTrade;
}

describe("the tenor on an order row", () => {
  it("is the trade's tenor on both rows of a hedged call: the future's month is not a second tenor", () => {
    const option = leg({ contract: "EUUK7 C1085", contract_type: "call", strike: 1.085 });
    const hedge = leg({ leg_idx: 1, contract: "6EM7", contract_type: "future", side: "SELL" });
    const t = trade([option, hedge], "6M", "Vanilla Call");
    expect(legBlotterLabel(t, option)).toContain("Vanilla Call 6M");
    expect(legBlotterLabel(t, hedge)).toContain("Vanilla Call 6M");
  });

  it("is each leg's own month when the OPTION legs sit on two months (calendar)", () => {
    const near = leg({ contract: "EUUG7 C1085", contract_type: "call", strike: 1.085, side: "SELL" });
    const far = leg({ leg_idx: 1, contract: "EUUJ7 C1085", contract_type: "call", strike: 1.085 });
    const t = trade([near, far], "2M", "Calendar");
    expect(legBlotterLabel(t, near)).toContain("Calendar 2M");
    expect(legBlotterLabel(t, far)).toContain("Calendar 4M");
  });
});

// Trade 109 on prod, 2026-12-02: a 25Δ risk reversal whose call row read "10Δc".
describe("the delta wing on an order row", () => {
  const call = leg({ contract: "EUUH7 C1115", contract_type: "call", strike: 1.1143 });
  const put = leg({ leg_idx: 1, contract: "EUUH7 P1065", contract_type: "put", strike: 1.0668, side: "SELL" });

  it("comes from the booked type when the displayed name carries none", () => {
    const t = { ...trade([call, put], "3M", "Risk Reversal"), structure_type: "risk reversal 25d" } as SubmittedTrade;
    expect(legBlotterLabel(t, call)).toBe("Risk Reversal 3M · Buy Call 25Δc");
    expect(legBlotterLabel(t, put)).toBe("Risk Reversal 3M · Sell Put 25Δp");
  });

  it("is left out when the trade declares none, never guessed from the strike", () => {
    const t = { ...trade([call, put], "3M", "Butterfly"), structure_type: "butterfly" } as SubmittedTrade;
    expect(legBlotterLabel(t, call)).toBe("Butterfly 3M · Buy Call");
  });
});
