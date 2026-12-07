import { useState } from "react";

const PREFIX = "watering-optimization:";

function read(key: string, fallback: boolean): boolean {
  try {
    const stored = window.localStorage.getItem(PREFIX + key);
    return stored === null ? fallback : stored === "1";
  } catch {
    // Storage can be blocked, as in a private window: the flag then lives for the page only.
    return fallback;
  }
}

// A yes/no the owner's browser remembers between visits, such as a display toggle. Never part of the plan.
export function usePersistedFlag(key: string, fallback: boolean): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(() => read(key, fallback));
  function change(next: boolean) {
    setOn(next);
    try {
      window.localStorage.setItem(PREFIX + key, next ? "1" : "0");
    } catch {
      // Not remembered; still changed.
    }
  }
  return [on, change];
}
