# an id that is not a user is read as an owner: the tickets claim_todo gave it

lens: owner, todos: [True] (the done one is left out), contacts 0, deals 0
unknown and unclaimed: 0 items

# a user still gets the assignments lens, reading only the assigned rows

lens: user, 1 todos, the newly assigned one among them: True
todos reads: [(500, 0)]
