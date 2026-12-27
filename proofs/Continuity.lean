/- Preserve the decision for one proposed submission across *all* histories of
   classified observations. Classification and persistence are checked separately. -/
namespace Doctor.Continuity

inductive Budget where
  | fresh | once | exhausted | known
  deriving DecidableEq

inductive Impact where
  | unrelated | refused | live
  deriving DecidableEq

inductive Directive where
  | record | withdraw | restore | link

inductive Origin where
  | brief | request | gap | bug | idea

inductive Direction where
  | withdraw | reopen | restate

inductive Role where
  | withdraw | reopen | add | restate | record
  deriving BEq

-- @production-budget

-- A position may name several objects with different roles. A decision only
-- constrains its own object. Distinctness of a new delivery is checked separately.
def assignedRole : Direction → Role
  | .withdraw => .withdraw
  | .reopen => .reopen
  | .restate => .restate

theorem bindingRole (d : Direction) (target : Bool) (role : Role) :
    claim d target role = (!target || role == .record || role == assignedRole d) := by
  cases d <;> cases target <;> cases role <;> rfl

#print axioms bindingRole

-- Supporting work never creates another mandate, even with valid evidence.
theorem repeatedOrder (o : Origin) (accepted withdrawn whole : Bool) :
    canRepeat o accepted withdrawn whole =
      (match o with
       | .bug => false
       | .idea => false
       | .brief => accepted && !withdrawn && whole
       | .gap => accepted && !withdrawn && whole
       | .request => accepted && !withdrawn && whole) := by
  cases o <;> cases accepted <;> cases withdrawn <;> cases whole <;> rfl

#print axioms repeatedOrder

-- Rejected inputs leave the prior decision intact. The transition table comes
-- from scope_step, which checks the outcome of the actual write before commit.
def applyOld (withdrawn : Bool) (d : Directive) : Bool :=
  (scopeStep withdrawn true d).getD withdrawn

theorem oldCannotGovern (withdrawn : Bool) (ds : List Directive) :
    ds.foldl applyOld withdrawn = withdrawn := by
  induction ds with
  | nil => rfl
  | cons d ds ih =>
    have keep : applyOld withdrawn d = withdrawn := by cases withdrawn <;> cases d <;> rfl
    rw [List.foldl_cons, keep]
    exact ih

theorem laterControls (w : Bool) :
    scopeStep w false .withdraw = some true ∧ scopeStep w false .restore = some false ∧
    scopeStep w false .link = some w ∧ scopeStep w false .record = none ∧
    scopeStep w true .record = some w ∧ scopeStep w true .withdraw = none ∧
    scopeStep w true .restore = none ∧ scopeStep w true .link = none := by
  cases w <;> exact ⟨rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl⟩

#print axioms oldCannotGovern
#print axioms laterControls

def run (start : Budget) (events : List Impact) : Budget :=
  events.foldl step start

theorem unchangedByOther (b : Budget) : step b .unrelated = b := by
  cases b <;> rfl

theorem retryOnce :
    allowed .fresh = true ∧ allowed (step .fresh .refused) = true :=
  ⟨rfl, rfl⟩

private theorem noReset (events : List Impact) (b : Budget) (h : b ≠ .fresh) :
    run b events ≠ .fresh := by
  induction events generalizing b with
  | nil => exact h
  | cons x xs ih =>
    apply ih (step b x)
    cases b <;> cases x <;> first | contradiction | intro h' ; contradiction

private theorem staysClosed (events : List Impact) (b : Budget) (h : allowed b = false) :
    allowed (run b events) = false := by
  induction events generalizing b with
  | nil => exact h
  | cons x xs ih =>
    apply ih (step b x)
    cases b <;> cases x <;> first | rfl | contradiction

theorem cannotForgetSuccess (b : Budget) (later : List Impact) :
    run (step b .live) later = .known ∧ allowed (run (step b .live) later) = false := by
  have stable : run .known later = .known := by
    induction later with
    | nil => rfl
    | cons x xs ih => cases x <;> exact ih
  have arrived : step b .live = .known := by cases b <;> rfl
  rw [arrived, stable]
  exact ⟨rfl, rfl⟩

theorem noThirdAttempt (b : Budget) (between later : List Impact) :
    allowed (run (step (run (step b .refused) between) .refused) later) = false := by
  apply staysClosed
  have used : step b .refused ≠ .fresh := by cases b <;> intro h <;> contradiction
  have bound := noReset between (step b .refused) used
  generalize run (step b .refused) between = current at *
  cases current <;> first | rfl | contradiction

#print axioms unchangedByOther
#print axioms retryOnce
#print axioms cannotForgetSuccess
#print axioms noThirdAttempt

inductive Send where
  | eastdirect | eastlost | westdirect | westlost

-- Count original operations, independently of how a replay classified their receipts.
def frontier (trace : List Send) (observed : List Bool) : Bool :=
  let east := trace.filter (fun s => match s with
    | .eastdirect | .eastlost => true
    | .westdirect | .westlost => false)
  let west := trace.length - east.length
  let decisions := [decide (east.length < 2), decide (west < 2), true, true]
  observed == decisions ++ decisions ++ decisions

end Doctor.Continuity
