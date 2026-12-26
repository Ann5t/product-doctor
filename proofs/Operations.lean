/- Check the *shipped* transition table. The independent specification groups
   outcomes by external effects, irrespective of task priority and version. -/
namespace Doctor
namespace Operations

inductive Phase where
  | idle | working | reading | sending | unknown | due | verifying
  deriving DecidableEq
inductive Signal where
  | work | read | submit | verify | lost | done | absent | accept | interim | sample
  deriving DecidableEq

-- The verifier inserts all transitions from the Python function here.
-- @production-transition

-- Laws are stated as permitted outcomes. Missing a route is as serious as
-- granting an invalid one, so the rejected case also has an obligation.
def allowed (p : Phase) (c : Signal) : Bool :=
  match c with
  | .work | .read | .submit => p == .idle
  | .verify => p == .due
  | .done | .absent => p == .working || p == .sending || p == .unknown
  | .lost => p != .idle && p != .due
  | .accept => p == .reading || p == .working || p == .verifying || p == .sending
  | .interim | .sample => p == .reading || p == .working || p == .verifying

def post (p : Phase) (c : Signal) (q : Phase) : Bool :=
  match q with
  | .reading => c == .read
  | .working => c == .work
  | .sending => c == .submit
  | .verifying => c == .verify
  | .unknown => c == .lost && p != .reading && p != .verifying
  | .due => c == .done || (p == .verifying && c != .accept)
  | .idle => c == .absent || c == .accept || (p == .reading && c == .lost) ||
      (p != .verifying && (c == .sample || c == .interim))

def conforms (p : Phase) (c : Signal) : Bool :=
  (actual p c).isSome == allowed p c &&
    match actual p c with
    | some q => post p c q
    | none => true

theorem checked (p : Phase) (s : Signal) : conforms p s = true := by
  cases p <;> cases s <;> rfl

-- The only route to accepting a confirmed result also supports sampling.
theorem canSample : actual .due .verify = some .verifying ∧
    actual .verifying .sample = some .due ∧ actual .verifying .accept = some .idle :=
  ⟨rfl, rfl, rfl⟩

-- From submission itself, through any number of losses, pauses or rejected commands.
def unresolved (p : Phase) := p == .sending || p == .unknown
def noAnswer (c : Signal) := c != .done && c != .absent && c != .accept
def advance (p : Phase) (c : Signal) := (actual p c).getD p

theorem preserve (p : Phase) (c : Signal)
    (u : unresolved p = true) (h : noAnswer c = true) :
    unresolved (advance p c) = true := by
  cases p <;> first | contradiction | cases c <;> first | contradiction | rfl

private theorem both {a b : Bool} (h : (a && b) = true) : a = true ∧ b = true := by
  cases a <;> cases b <;> first | contradiction | exact ⟨rfl, rfl⟩

theorem noResubmit (cs : List Signal) (p : Phase)
    (u : unresolved p = true) (h : cs.all noAnswer = true) :
    actual (cs.foldl advance p) .submit = none := by
  induction cs generalizing p with
  | nil => cases p <;> first | contradiction | rfl
  | cons c cs ih =>
    have pair := both (List.all_cons.symm.trans h)
    exact ih (advance p c) (preserve p c u pair.left) pair.right

theorem readOnly (c : Signal) (q : Phase) (h : actual .due c = some q) :
    c = .verify ∧ q = .verifying := by
  cases c <;> first | contradiction | exact ⟨rfl, (Option.some.inj h).symm⟩

end Operations

#print axioms Operations.checked
#print axioms Operations.canSample
#print axioms Operations.noResubmit
#print axioms Operations.readOnly
end Doctor
