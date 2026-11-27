import { rebase } from "./rebase";

test("rebases to first positive value", () => {
  expect(rebase([null, -5, 20, 30])).toEqual({ values: [null, -25, 100, 150], baseIndex: 2 });
});

test("returns null when no positive value", () => {
  expect(rebase([null, -1, 0])).toBeNull();
  expect(rebase([])).toBeNull();
});
