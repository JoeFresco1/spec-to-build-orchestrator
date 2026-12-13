---- MODULE Smoke ----
EXTENDS Naturals, Sequences
CONSTANT N
VARIABLE x, h
Init == x = 0 /\ h = <<0>>
Next == /\ x < N
        /\ x' = x + 1
        /\ h' = Append(h, x')
Spec == Init /\ [][Next]_<<x,h>>
TypeOK == x \in 0..N
Nondecreasing(s) == \A i \in 1..(Len(s)-1) : s[i] <= s[i+1]
HistOK == Nondecreasing(h)
====
