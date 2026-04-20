# RecruitMind Stress Validation Scenarios

Use these scenarios after feature work or before a demo to pressure-test the system like a real recruiting team would.

## 1. Cross-Role Scope Separation

Goal: prove the same resume can be analyzed differently for different jobs without leaking context.

Setup:
- Create two roles with meaningfully different requirements, such as `Senior Platform Engineer` and `Product Frontend Engineer`.
- Upload one strong backend resume, one strong frontend resume, and one mixed-but-noisy resume.

Challenge:
- Run analysis for both roles.
- Ask the copilot to summarize top fits for each role in separate threads.
- Switch the selected role and revisit Insights, Review, and Candidates.

Expected:
- Rankings change by role.
- Skill-gap messaging changes by role.
- The copilot thread keeps its conversation history but uses the newly selected job scope when asked role-specific questions.

Failure signals:
- The same candidate ordering appears for both roles.
- Skill-gap summaries stay identical after switching jobs.
- Copilot answers mention the wrong role or wrong candidate pool.

## 2. Adversarial Resume Quality

Goal: make sure noisy resumes do not beat evidence-backed resumes.

Setup:
- Upload one genuinely strong resume.
- Upload one keyword-stuffed resume with duplicated skills, weak timeline evidence, or missing contact details.
- Upload one partial resume with limited but relevant experience.

Challenge:
- Run role analysis with a strict prompt about evidence quality and anomaly detection.
- Compare candidates.
- Review flagged results.

Expected:
- The truly strong resume ranks above the keyword-stuffed one.
- Suspicious resumes surface anomalies or reviewer caution.
- Compare output includes clear strengths and gaps instead of raw score-only output.

Failure signals:
- Keyword repetition beats real experience depth.
- Reviewer status never reflects risk.
- Compare output collapses into shallow generic text.

## 3. Monitor and Digest Follow-Through

Goal: validate that monitors create actionable follow-up rather than dead-end alerts.

Setup:
- Enable `strong_new_applicants`, `stalled_candidates`, and `daily_digest`.
- Leave at least one candidate untouched long enough to become stale.
- Keep one flagged or pending candidate in the pool.

Challenge:
- Refresh digests from Insights.
- Open monitor mode in the copilot.
- Trigger outreach drafting for a strong candidate.

Expected:
- Insights shows current summaries for all enabled monitors.
- Monitor mode exposes digest cards that can be sent back into the copilot.
- Outreach drafts use the active role and candidate evidence.

Failure signals:
- Digests do not refresh with current pipeline state.
- Monitor cards do not lead to useful next steps.
- Outreach text ignores role-specific strengths or sounds generic.

## 4. Conversation Continuity Under Context Changes

Goal: confirm the copilot remains usable across long sessions and context switches.

Setup:
- Start a thread on one role and one candidate.
- Ask at least five mixed questions: role-fit summary, missing skills, review guidance, interview themes, and next-step recommendation.

Challenge:
- Change the selected candidate.
- Switch operating modes between `Ask`, `Plan`, `Run`, and `Monitor`.
- Return to the original thread and continue.

Expected:
- The active thread remains intact.
- Enter-to-send and Shift+Enter continue to work.
- Mode changes affect answer framing without breaking thread continuity.

Failure signals:
- Composer loses focus or becomes unusable after the first message.
- The app silently starts a new thread when context changes.
- Responses forget recent conversation context inside the same thread.

## 5. Bulk Recruiter Actions Safety

Goal: test that high-leverage actions remain visible and bounded.

Setup:
- Add multiple candidates to a role.
- Select several rows in the candidate table and several rows in the resume library table.

Challenge:
- Run bulk analysis from Candidates.
- Add multiple resumes from Library.
- Trigger approvals through the copilot only after preview prompts.

Expected:
- Bulk operations produce visible feedback in the workflow activity panel and toast layer.
- Candidate tables keep row state stable while mutations run.
- Approval flows require a confirmation-style follow-up rather than silently mutating state.

Failure signals:
- Nothing visible happens after clicking bulk actions.
- Row selection resets unexpectedly during a mutation.
- Approval commands mutate state without an explicit preview or confirmation step.

## 6. Scale and Layout Check

Goal: confirm the UI still works when data grows past card-based layouts.

Setup:
- Load at least 20 resumes and 10+ role candidates.
- Use both dark and light themes.

Challenge:
- Sort candidate and resume tables by different dimensions.
- Select all rows, then deselect specific rows.
- Open Insights and Review after several queued actions.

Expected:
- Tables remain readable without overlap.
- Sorting, bulk selection, and per-row actions remain usable.
- Theme contrast stays legible in both light and dark modes.

Failure signals:
- Cards or widgets overlap.
- Table columns collapse into unreadable layouts.
- Text contrast becomes too weak in one theme.
