"""Contest limits. All of them live on the CONTEST record (`max_outstanding`, `min_interval_s`, `freeze_min`), so they are changed per contest
without a deploy (Store.set_limits, or put the same keys in a config like the one below). Defaults when a key is missing: 2 outstanding, no
minimum interval, as before. The college-contest configuration the owner approved:"""
COLLEGE_CONTEST = {
    "freeze_min": 30,          # public scoreboard freezes for the last 30 minutes
    "max_outstanding": 2,      # at most 2 submissions waiting or running per contestant (approved)
    "min_interval_s": 10,      # at least 10 s between one contestant's submissions (approved)
}
