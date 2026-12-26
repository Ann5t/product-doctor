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

def rule (p : Phase) (c : Signal) : Option Phase :=
  let whenIdle := fun (q : Phase) => if p == .idle then some q else none
  let trial := p == .working || p == .reading
  match c with
  | .work => whenIdle .working
  | .read => whenIdle .reading
  | .submit => whenIdle .sending
  | .verify => if p == .due then some .verifying else none
  | .lost =>
    if p == .reading then some .idle
    else if p == .verifying then some .due
    else if p == .sending || p == .unknown || p == .working then some .unknown
    else none
  | .done | .absent =>
    if p == .working || p == .sending || p == .unknown then
      some (if c == .done then .due else .idle)
    else none
  | .accept => if trial || p == .sending || p == .verifying then some .idle else none
  | .interim => if trial then some .idle else if p == .verifying then some .due else none
  | .sample => if trial then some .idle else none

-- From submission itself, through any number of losses, pauses or rejected commands.
def unresolved (p : Phase) := p == .sending || p == .unknown
def noAnswer (c : Signal) := c != .done && c != .absent && c != .accept
def advance (p : Phase) (c : Signal) := (rule p c).getD p

theorem preserve (p : Phase) (c : Signal)
    (u : unresolved p = true) (h : noAnswer c = true) :
    unresolved (advance p c) = true := by
  cases p <;> first | contradiction | cases c <;> first | contradiction | rfl

private theorem both {a b : Bool} (h : (a && b) = true) : a = true ∧ b = true := by
  cases a <;> cases b <;> first | contradiction | exact ⟨rfl, rfl⟩

theorem noResubmit (cs : List Signal) (p : Phase)
    (u : unresolved p = true) (h : cs.all noAnswer = true) :
    rule (cs.foldl advance p) .submit = none := by
  induction cs generalizing p with
  | nil => cases p <;> first | contradiction | rfl
  | cons c cs ih =>
    have pair := both (List.all_cons.symm.trans h)
    exact ih (advance p c) (preserve p c u pair.left) pair.right

theorem readOnly (c : Signal) (q : Phase) (h : rule .due c = some q) :
    c = .verify ∧ q = .verifying := by
  cases c <;> first | contradiction | exact ⟨rfl, (Option.some.inj h).symm⟩

end Operations

#print axioms Operations.noResubmit
#print axioms Operations.readOnly
end Doctor
