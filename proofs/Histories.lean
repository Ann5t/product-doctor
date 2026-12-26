/- Contracts for complete, bounded histories. Each row contains the command,
   whether the real ledger committed it, and the action and target after reopening it.
   Target 0 means no selection. Other numbers are task positions in that fixture. -/
namespace Doctor
namespace Histories

structure Point (α : Type) where
  input : α
  committed : Bool
  action : Action
  target : Nat

def trace {σ α : Type} (advance : σ → α → Option σ) (view : σ → Action × Nat) :
    σ → List (Point α) → Bool
  | _, [] => true
  | s, p :: rest =>
    let result := advance s p.input
    let next := result.getD s
    p.committed == result.isSome && (p.action, p.target) == view next &&
      trace advance view next rest

-- PDF, font repair, editor. Only a live hard requirement can keep a repair alive.
inductive Client where
  | none | idea | ordered | dependent
  deriving DecidableEq
inductive Repair where
  | absent | needed | running | passed | blocked
  deriving DecidableEq
structure Scope where
  pdf : Bool := true
  repair : Repair := .absent
  editor : Client := .none
inductive ScopeOp where
  | bug | add (client : Client) | cancel (fresh : Bool) | restore | beginFix | fixed | offline

def scopeView (s : Scope) : Action × Nat :=
  let needed := s.pdf || s.editor == .dependent
  if needed && s.repair == .running then (.inspect, 2)
  else if needed && s.repair == .needed then (.work, 2)
  else if needed && s.repair == .blocked then (.review, 0)
  else if s.pdf then (.work, 1)
  else if s.editor == .ordered || s.editor == .dependent then (.work, 3)
  else (.review, 0)

def scopeStep (s : Scope) : ScopeOp → Option Scope
  | .bug => some {s with repair := .needed}
  | .add c => some {s with editor := c}
  | .cancel fresh => if fresh then some {s with pdf := false} else none
  | .restore => some {s with pdf := true}
  | .beginFix => if scopeView s == (.work, 2) then some {s with repair := .running} else none
  | .fixed => if s.repair == .running then some {s with repair := .passed} else none
  | .offline => some {s with repair := .blocked}

def scope := trace scopeStep scopeView {}

-- A submitted request remains unconfirmed when the supporting report is withdrawn.
inductive Phase where
  | report | reading | ready | sent | unknown | offline | exists | absent
  | verify | retry | checking | passed | closed
  deriving DecidableEq
inductive Publish where
  | readReport | acceptedReport | submit | cancel | hold | resume | disconnected
  | reconnect | found | notFound | detach | verify | acknowledge | repeatOp | close | noNews
  deriving DecidableEq

def publishStep (s : Phase × Bool) (op : Publish) : Option (Phase × Bool) :=
  if s.2 then (if op == .resume then some (s.1, false) else none)
  else if op == .hold then some (s.1, true)
  else
    let advance := fun (required : Publish) (next : Phase) =>
      if op == required then some (next, false) else none
    match s.1 with
    | .report => advance .readReport .reading
    | .reading => advance .acceptedReport .ready
    | .ready => advance .submit .sent
    | .sent => advance .cancel .unknown
    | .unknown =>
      if op == .found then some (.exists, false)
      else if op == .notFound then some (.absent, false)
      else advance .disconnected .offline
    | .offline => advance .reconnect .unknown
    | .exists => advance .detach .verify
    | .absent => advance .detach .retry
    | .verify => advance .verify .checking
    | .retry => advance .repeatOp .checking
    | .checking => advance .acknowledge .passed
    | .passed => advance .close .closed
    | .closed => none

def publishView (s : Phase × Bool) : Action × Nat :=
  if s.2 then (.pause, 0) else
  match s.1 with
  | .report => (.work, 1)
  | .reading => (.inspect, 1)
  | .ready | .verify | .retry => (.work, 2)
  | .sent | .unknown | .checking => (.inspect, 2)
  | .closed => (.deliver, 0)
  | .offline | .exists | .absent | .passed => (.review, 0)

def pending := trace publishStep publishView (.report, false)

-- Receipt identities are independent of byte equality. Approval steps are transparent.
structure Chain where
  last : Nat
  current : Nat := 1
  busy : Bool := false
  closed : Bool := false
inductive Place where
  | candidate | publicCopy | elsewhere
  deriving DecidableEq
inductive Transfer where
  | visit (k : Nat) | save (k : Nat) (sameBytes : Bool) | finish (locations : List Place)

def transferStep (s : Chain) : Transfer → Option Chain
  | .visit k => if !s.busy && k == s.current && k <= s.last then some {s with busy := true} else none
  | .save k sameBytes =>
    if s.busy && k == s.current && sameBytes then
      some {s with current := s.current + 1, busy := false}
    else none
  | .finish locations =>
    if s.current > s.last && locations.length == 2 &&
       locations.contains .candidate && locations.contains .publicCopy then
      some {s with closed := true}
    else none

def transferView (s : Chain) : Action × Nat :=
  if s.closed then (.deliver, 0)
  else if s.current > s.last then (.review, 0)
  else (if s.busy then .inspect else .work, s.current)

def copies (steps : Nat) := trace transferStep transferView {last := steps}

-- An observation is the same in every run. Only build, scope or conditions can differ.
structure Run where
  nextBuild : Bool
  full : Bool
  otherMethod : Bool
  deriving DecidableEq
inductive Result where
  | passed | sample | progress
  deriving DecidableEq
inductive TryOp where
  | run (r : Run) | record (outcome : Result) | offline | restore
structure Cycle where
  active : Option Run := none
  tried : List Run := []
  seen : List (Bool × Bool) := []
  sample : Option Bool := none
  closed : Bool := false

def retryStep (s : Cycle) : TryOp → Option Cycle
  | .run r =>
    if s.closed || s.active.isSome || s.tried.contains r ||
       (r.full && s.sample != some r.nextBuild) then none
    else some {s with active := some r, tried := r :: s.tried}
  | .offline => some {s with active := none, closed := true}
  | .restore => if s.closed then some {} else none
  | .record outcome => do
    let r ← s.active
    let observation := (r.nextBuild, r.full)
    if s.seen.contains observation then none
    else some {s with active := none, seen := observation :: s.seen,
                      sample := if outcome == .sample then some r.nextBuild else none,
                      closed := outcome == .passed}

def retryView (s : Cycle) : Action × Nat :=
  if s.closed then (.review, 0)
  else (if s.active.isSome then .inspect else .work, 1)

def retry := trace retryStep retryView {}

-- A newly declared release needs versioned input, including its indirect prerequisites.
inductive LateOp where
  | startTask (k : Nat) (versioned : Bool) | passed (k : Nat) | release
structure Late where
  cursor : Nat := 1
  busy : Bool := false
  declared : Bool := false
  stamped : Bool := false

def lateStep (s : Late) : LateOp → Option Late
  | .startTask k stamped =>
    if k != s.cursor || s.busy || (s.declared && !stamped) then none
    else some {s with busy := true, stamped := if k == 1 then stamped else s.stamped}
  | .passed k =>
    if s.busy && k == s.cursor then some {s with cursor := k + 1, busy := false} else none
  | .release => some {s with declared := true, cursor := if s.stamped then 3 else 1}

def lateView (s : Late) : Action × Nat :=
  if s.cursor > (if s.declared then 3 else 2) then (.review, 0)
  else (if s.busy then .inspect else .work, s.cursor)

def late := trace lateStep lateView {}

-- These properties quantify over the contract, beyond the concrete histories above.
theorem scopeOrder (s : Scope) (client : Client) :
    (scopeStep s (.cancel true) >>= fun p => scopeStep p (.add client)) =
    (scopeStep s (.add client) >>= fun p => scopeStep p (.cancel true)) := by
  rfl

theorem noSubstitute (s : Chain) (step : Nat) :
    transferStep s (.save step false) = none := by
  change (if (s.busy && step == s.current && false) then _ else none) = none
  cases (s.busy && step == s.current) <;> rfl

def waiting (s : Phase × Bool) := s.1 == .unknown || s.1 == .offline
def noReceipt (op : Publish) := op != .found && op != .notFound
def advance (s : Phase × Bool) (op : Publish) := (publishStep s op).getD s

theorem waitOne (s : Phase × Bool) (op : Publish)
    (h : waiting s = true) (u : noReceipt op = true) : waiting (advance s op) = true := by
  rcases s with ⟨p, paused⟩
  cases p <;> first | contradiction | cases paused <;> cases op <;> first | contradiction | rfl

private theorem splitAnd {a b : Bool} (h : (a && b) = true) : a = true ∧ b = true := by
  cases a <;> cases b <;> first | contradiction | exact ⟨rfl, rfl⟩

theorem noRepeatUntilReceipt (steps : List Publish) (s : Phase × Bool)
    (h : waiting s = true) (u : steps.all noReceipt = true) :
    publishStep (steps.foldl advance s) .repeatOp = none := by
  induction steps generalizing s with
  | nil =>
    rcases s with ⟨p, paused⟩
    cases p <;> first | contradiction | cases paused <;> rfl
  | cons head tail ih =>
    have pair := splitAnd (List.all_cons.symm.trans u)
    exact ih (advance s head) (waitOne s head h pair.left) pair.right

end Histories

#print axioms Histories.scopeOrder
#print axioms Histories.noSubstitute
#print axioms Histories.noRepeatUntilReceipt
end Doctor
