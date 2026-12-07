import { useEffect, useRef, useState } from "react";
import { ApiError, type PlannerApi } from "../api/client";
import type { Acceptance, Plan, PlanWarning } from "../api/types";

interface AcceptFlow {
  // What the dialog lists; the dialog is open while this is set.
  warnings: PlanWarning[] | null;
  // The warnings are being read or the plan accepted.
  busy: boolean;
  // Why the last try failed, as the API names it; null after a try that went through.
  failure: string | null;
  // Reads the warnings and accepts the plan, after the dialog when there is something to check; `then` runs once it is
  // accepted. Validation never blocks: the dialog's only other way out is going back to editing.
  request: (then?: () => void) => void;
  // The owner accepts despite the warnings.
  accept: () => void;
  // The owner goes back to editing.
  cancel: () => void;
}

// Accepting the plan: "Gotowe — przejdź do zakupów", the Zakupy step on the rail, and "Zaakceptuj ponownie" all come here.
export function useAcceptance(plan: Plan | null, api: PlannerApi, onAccepted: (acceptance: Acceptance) => void): AcceptFlow {
  const [warnings, setWarnings] = useState<PlanWarning[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const latest = useRef({ plan, api, onAccepted });
  latest.current = { plan, api, onAccepted };
  // What to do once accepted, kept while the dialog is open.
  const then = useRef<() => void>(() => {});
  // Bumped when a try ends or the plan changes hands, so that answers to an earlier try are ignored.
  const attempt = useRef(0);

  const planId = plan?.id;
  useEffect(() => {
    attempt.current++;
    setWarnings(null);
    setBusy(false);
    setFailure(null);
  }, [planId]);

  function fail(error: unknown) {
    setBusy(false);
    setFailure(error instanceof ApiError ? error.code : "unknown");
  }

  function accepting(mine: number) {
    const { plan: current, api: server } = latest.current;
    if (current === null) return;
    setBusy(true);
    server.acceptPlan(current.id).then(
      (acceptance) => {
        if (mine !== attempt.current) return;
        attempt.current++;
        setBusy(false);
        setWarnings(null);
        latest.current.onAccepted(acceptance);
        then.current();
      },
      (error: unknown) => {
        if (mine === attempt.current) fail(error);
      },
    );
  }

  function request(next: () => void = () => {}) {
    const { plan: current, api: server } = latest.current;
    if (current === null || busy) return;
    const mine = ++attempt.current;
    then.current = next;
    setFailure(null);
    setBusy(true);
    server.getWarnings(current.id).then(
      (found) => {
        if (mine !== attempt.current) return;
        if (found.length === 0) return accepting(mine);
        setBusy(false);
        setWarnings(found);
      },
      (error: unknown) => {
        if (mine === attempt.current) fail(error);
      },
    );
  }

  return {
    warnings,
    busy,
    failure,
    request,
    accept: () => accepting(attempt.current),
    cancel: () => {
      attempt.current++;
      setWarnings(null);
    },
  };
}
