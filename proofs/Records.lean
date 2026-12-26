/- Compiled after Policy.lean. Infer the facts from the same small records the
   production entry points receive, never from their precomputed ready lists. -/
namespace Doctor
namespace Records

inductive Step where
  | todo | stalled | passed | blocked | withdrawn | idea
  deriving DecidableEq
inductive Link where
  | free | after | needs
  deriving DecidableEq
inductive Pick where
  | none | left | right
  deriving DecidableEq

def outstanding (s : Step) : Bool :=
  s == .todo || s == .stalled || s == .blocked

def available (s : Step) : Bool := s == .todo || s == .stalled

-- The second task may depend on the first. An urgent first task never yields.
def view (a b : Step) (link : Link) (urgent paused pending reviewed : Bool)
    (answer : Action) (selected : Pick) (complete remA remB blockedA blockedB : Bool) : Bool :=
  let left := available a
  let right := available b && match link with
    | .free => true
    | .after => !outstanding a
    | .needs => a == .passed
  let pick : Pick :=
    if pending then .left
    else if right && (!left || (!urgent && a == .stalled && b == .todo)) then .right
    else if left then .left else .none
  let stalled := (pick == .left && a == .stalled) || (pick == .right && b == .stalled)
  chooseLaw paused pending (left || right) stalled reviewed (outstanding a || outstanding b) answer &&
    selected == (if paused then .none else pick) && complete == (answer == .deliver) &&
    remA == outstanding a && remB == outstanding b &&
    blockedA == (a == .blocked) &&
    blockedB == (b == .blocked || (outstanding b && link == .needs && a == .withdrawn))

-- Attempt the second task. With a dependency the first has already passed.
-- Otherwise both are ready, so a non-urgent switch needs a reason.
def trial (needs urgent explained sameBuild full sameSample allowed : Bool) : Bool :=
  allowed == ((if needs then sameBuild else (!urgent && explained)) && (!full || sameSample))

inductive Local where
  | omitted | offline | installed
  deriving DecidableEq
inductive Claim where
  | missing | offline | oldBuild | installed
  deriving DecidableEq
inductive Result where
  | reject | blocked | deliver
  deriving DecidableEq

-- The source always requires both publication and local use. The closing input
-- can omit the second clause, omit an observation, or name the wrong build.
def closing (localState : Local) (reread : Bool) (claim : Claim) (result : Result) : Bool :=
  result == (if !reread then .reject
    else if localState == .installed && claim == .installed then .deliver
    else if localState == .offline && claim == .offline then .blocked
    else .reject)

end Records
end Doctor
