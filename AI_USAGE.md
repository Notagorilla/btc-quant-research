# AI usage

**Tool:** Claude Code (Anthropic), in VS Code, with access to the repository and a shell.

## Where I used it

- **Before 5 Dec (collector, grid, baseline, R1):** **TODO — fill in before submitting:**
  how the collector, `build_grid.py`, the features and the R1 entry were produced, and
  which parts were mine.
- **5–7 Dec, extensively.**
  - *Learning:* plain-language explanations of order books, OFI, queue imbalance, and the
    5 s vs 30 s targets.
  - *Code:* the alternative validation schemes (`cv.py`), R2 (`zeros.py`), R3
    (`schemes.py`), R4 (`leadlag_ms.py`), `make_sample.py` and the tests for each.
  - *Write-ups:* drafts of the DECISIONS entries, the notebook narrative and this README.
- **External review (7 Dec).** I gave the GitHub repository to ChatGPT for an
  independent review. It found real problems: the sample data was not tracked by git,
  R4's first comparison changed clock and series at once (my reading of it was wrong),
  M3 overstated the gap rule, A and B were not row-paired, the break-even thresholds
  look ahead, and others. Claude Code then measured each one, ran one post-hoc control
  for R4 on pre-holdout data, and fixed or documented each (DECISIONS E1). A second
  round of review showed that E1's own latency argument did not hold; the follow-up
  check (`latency_t.py`) and the corrected wording are in DECISIONS E2. The frozen
  models were not changed.
- **To be able to explain every line:** I had it annotate every module with extra
  explanatory comments on a separate local branch (not submitted). Then I went through the
  code module by module and asked about the parts I did not follow. One example is why
  purged blocked K-fold may train on data *after* the test block.

## Where I did not let it decide

- **Which questions to test, and when.** I chose to add ideas 08 and 14 and to go back
  and test the millisecond lead (R4).
- **Every pre-registration.** I agreed to each hypothesis and falsification rule before
  it was committed and run.
- **How to handle the holdout.** After H1 I chose to give R4 one declared look at the
  holdout period and disclose it. The alternative, changing the models and re-running
  the holdout, was on the table and I rejected it.

## Where it led me wrong, and how I caught it

- **It answered a millisecond question with a one-second instrument, and called the
  answer complete.** The R1 design tested "does the perp lead, and by how many ms?" with
  a 1 s forecasting grid and 100 ms cross-correlation bins. The assistant summarised R1
  as a clean refutation. Reading the results, I said the research felt shallow and
  asked why nothing was predictive. Only then did it point out that a 1 s grid cannot
  see a lead shorter than ~100 ms by construction. Testing it on raw ticks (R4) found a
  ~2 ms lead of perp trades over spot trades, replicated on the holdout period. Without that
  push the main finding would have been "no lead", which is only true at the
  resolutions I first measured.
- **It ran the holdout without asking whether the analysis was finished.** When I asked
  for the holdout evaluation, it warned that the models could not change afterwards, but
  not that I might still want new analyses. I then wanted R4, which is why the holdout
  has been looked at twice. That is disclosed in the README.

Smaller slips it made and corrected, which I checked:
- the holdout start time written as 19:36 instead of 19:34 in DECISIONS;
- a wrong cutoff in the sample-run command in `make_sample.py`'s docstring;
- an R3 chart that compared fold means across schemes in a misleading way (pooled IC
  panel added);
- `dq.py` crashing on an empty log line;
- in R4, attributing the local-clock reversal to the clock when the series had changed
  too (caught by the external review, not by me or by Claude Code).
- in E1, arguing from stream-level latency medians that the local-clock result was
  unbiased (caught in the second review round; the direct check showed a ~1 ms bias).

It also caught one of mine: in a summary I attributed the shuffled-K-fold flip at 5 s to
"labels sharing 29 s of price path". That is the 30 s overlap; at 5 s labels share 4 s.
