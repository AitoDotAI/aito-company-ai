# A good run, then a failed one

exit codes: 0, 3
output still goes to the journal: ['fine'], ['working', 'broken']
  <time> | start | 
  <time> | ok | 
  <time> | start | 
  <time> | fail | exit 3

# A run that is killed leaves its start behind

  <time> | start | 

# The record stays short, and a long outage doesn't lose the last success

200 lines, a success among them: False; last success kept: True

# A run against another instance is not recorded as one of ours

exit code 0, recorded: False
