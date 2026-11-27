export interface Rebased {
  values: (number | null)[];
  baseIndex: number;
}

/** Rescale so the first positive value becomes 100. Returns null if no value is positive. */
export function rebase(values: (number | null)[]): Rebased | null {
  const baseIndex = values.findIndex((v) => v !== null && v > 0);
  if (baseIndex === -1) return null;
  const base = values[baseIndex] as number;
  return {
    values: values.map((v) => (v === null ? null : (v / base) * 100)),
    baseIndex,
  };
}
