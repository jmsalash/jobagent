// The footnote under every table that shows both scores: two numbers, two questions.
export default function ScoreNote() {
  return (
    <p className="small muted score-note">
      <strong>Fit</strong>: could you do this job? The ad's must-haves weighted by how central each one is,
      with credit for closely related experience. <strong>Screening</strong>: would you get past the first
      filter (an applicant tracking system, or a recruiter skimming)? The ad read literally: stated years, named
      tools and titles, no credit for anything related. A high fit with a low screening score means you could
      do it, but the CV has to use the ad's own words.
    </p>
  )
}
