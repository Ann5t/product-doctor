/- Product Doctor · the contract consumes the answers of the shipped Python functions.
   Run python proofs/check.py to check the complete finite domains with the Lean kernel. -/
import Init
namespace Doctor

inductive Action where
  | pause | inspect | work | change | review | blocked | deliver
  deriving DecidableEq

inductive Op where
  | onPause | onResume | onTry | onFinish | onPass | onSample | onProgress | onStalled
  | onAdopt | onBlock | onWithdraw | onAdd | onFirst | onReopen | onDetach
  deriving DecidableEq

-- Specify what each reported answer implies, not a priority-ordered implementation.
def chooseLaw (paused pending ready stalled reviewed unfinished : Bool) : Action → Bool
  | .pause   => paused
  | .inspect => !paused && pending
  | .work    => !paused && !pending && ready && !stalled
  | .change  => !paused && !pending && ready && stalled
  | .review  => !paused && !pending && !ready && !reviewed
  | .blocked => !paused && !pending && !ready && reviewed && unfinished
  | .deliver => !paused && !pending && !ready && reviewed && !unfinished

-- An operation may have further preconditions (target, evidence, revision).
def permitsLaw (a : Action) (op : Op) (answer : Bool) : Bool :=
  answer == match op with
    | .onResume => a == .pause
    | .onTry => a == .work || a == .change
    | .onFinish => a == .review
    | .onPass | .onSample | .onProgress | .onStalled => a == .inspect
    | .onAdd | .onFirst | .onReopen | .onDetach => a != .pause && a != .inspect
    | .onPause | .onAdopt | .onBlock | .onWithdraw => a != .pause

def compatibleLaw (passed versioned same required answer : Bool) : Bool :=
  answer == (passed && (!versioned || same) && (!required || versioned))

def canSwitchLaw (ready urgent explained answer : Bool) : Bool :=
  answer == (ready && !urgent && explained)

def deferLaw (stalled urgent answer : Bool) : Bool :=
  answer == (stalled && !urgent)

def priorLaw (due required versioned conflict prior : Bool) : Bool :=
  if prior then due && (conflict || (required && !versioned))
  else !due || (!conflict && (!required || versioned))

def scaleLaw (full versioned sampleMatches answer : Bool) : Bool :=
  answer == (!full || (versioned && sampleMatches))

-- Arbitrarily many commitments. A verified delivery cannot coexist with even one
-- registered unfinished item. The caller owns the mapping from evidence to facts.
theorem noEarlyDelivery {α : Type} (remaining : List α)
    (paused pending ready stalled reviewed : Bool)
    (h : chooseLaw paused pending ready stalled reviewed (!remaining.isEmpty) .deliver = true) :
    paused = false ∧ pending = false ∧ ready = false ∧ reviewed = true ∧ remaining = [] := by
  cases remaining <;> cases paused <;> cases pending <;> cases ready <;> cases reviewed <;>
    first | contradiction | exact ⟨rfl, rfl, rfl, rfl, rfl⟩

theorem noWorkWhilePaused (op : Op) (h : permitsLaw .pause op true = true) :
    op = .onResume := by
  cases op <;> first | rfl | contradiction

theorem sameVersionRequired (passed same : Bool)
    (h : compatibleLaw passed true same true true = true) : passed = true ∧ same = true := by
  revert h
  cases passed <;> cases same <;> decide

#print axioms noEarlyDelivery
#print axioms noWorkWhilePaused
#print axioms sameVersionRequired

end Doctor
