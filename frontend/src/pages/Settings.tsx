import { useState } from "react";
import { getAuthUser } from "../services/auth";
import "../App.css";

function Settings() {
  const user = getAuthUser();

  const [emailNotify, setEmailNotify] = useState(
    () => localStorage.getItem("debugarena_email_notify") !== "false"
  );
  const [submissionAlert, setSubmissionAlert] = useState(
    () => localStorage.getItem("debugarena_submission_alert") !== "false"
  );
  const [notice, setNotice] = useState("");

  const handleToggleEmail = (checked: boolean) => {
    setEmailNotify(checked);
    localStorage.setItem("debugarena_email_notify", String(checked));
    setNotice("Browser notification preference saved locally.");
  };

  const handleToggleSubmission = (checked: boolean) => {
    setSubmissionAlert(checked);
    localStorage.setItem("debugarena_submission_alert", String(checked));
    setNotice("Browser alert preference saved locally.");
  };

  return (
    <>
      <header className="topbar">
        <div>
          <h2>Settings</h2>
          <p>Account details and local workspace preferences</p>
        </div>
      </header>

      {notice && (
        <p style={{ color: "#8ce0b5", marginBottom: "14px" }} role="status">
          {notice}
        </p>
      )}

      <section className="panel" style={{ marginBottom: "22px" }}>
        <div className="panel-heading">
          <h3>Authenticated Profile</h3>
          <span>Read-only account record</span>
        </div>

        <div className="assessment">
          <div>
            <h4>Full Name</h4>
            <p>{user?.full_name || "Recruiter"}</p>
          </div>
        </div>

        <div className="assessment">
          <div>
            <h4>Email</h4>
            <p>{user?.email || "—"}</p>
          </div>
        </div>

        <div className="assessment">
          <div>
            <h4>Role</h4>
            <p style={{ textTransform: "capitalize" }}>{user?.role || "recruiter"}</p>
          </div>
        </div>

        <p style={{ color: "#9da6bb", marginTop: "14px", fontSize: "13px" }}>
          Backend profile editing and password-reset endpoints are deferred in this
          release and cannot be modified from this screen.
        </p>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h3>Workspace Preferences</h3>
          <span>Stored locally in this browser only</span>
        </div>

        <div className="assessment">
          <div>
            <h4>Email Digest Flag (Local Browser Only)</h4>
            <p>Stored only in browser storage; does not trigger server emails</p>
          </div>
          <input
            type="checkbox"
            checked={emailNotify}
            onChange={(e) => handleToggleEmail(e.target.checked)}
            aria-label="Email digest flag"
          />
        </div>

        <div className="assessment">
          <div>
            <h4>Submission UI Highlight Flag (Local Browser Only)</h4>
            <p>Local browser preference for recruiter workspace checks</p>
          </div>
          <input
            type="checkbox"
            checked={submissionAlert}
            onChange={(e) => handleToggleSubmission(e.target.checked)}
            aria-label="Submission UI alert flag"
          />
        </div>
      </section>
    </>
  );
}

export default Settings;
