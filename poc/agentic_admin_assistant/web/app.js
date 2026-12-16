const form = document.querySelector("#question-form");
const questionInput = document.querySelector("#question");
const submitButton = document.querySelector("#submit-button");
const buttonLabel = document.querySelector("#button-label");
const errorMessage = document.querySelector("#error-message");
const result = document.querySelector("#result");
const answer = document.querySelector("#answer");
const evidenceList = document.querySelector("#evidence-list");
const evidenceCount = document.querySelector("#evidence-count");

document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => {
    questionInput.value = button.dataset.question;
    questionInput.focus();
  });
});

function renderEvidence(evidence) {
  evidenceList.replaceChildren();
  evidenceCount.textContent = `${evidence.length} tool${evidence.length === 1 ? "" : "s"}`;
  if (evidence.length === 0) {
    const empty = document.createElement("p");
    empty.className = "no-evidence";
    empty.textContent = "The assistant did not need to call a tool for this answer.";
    evidenceList.append(empty);
    return;
  }

  evidence.forEach((entry) => {
    const card = document.createElement("article");
    card.className = "evidence-card";
    const heading = document.createElement("h4");
    heading.textContent = entry.tool.replaceAll("_", " ");
    const data = document.createElement("pre");
    data.textContent = JSON.stringify(entry.result, null, 2);
    card.append(heading, data);
    evidenceList.append(card);
  });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = questionInput.value.trim();
  if (!question) return;

  errorMessage.hidden = true;
  result.hidden = true;
  submitButton.disabled = true;
  buttonLabel.textContent = "Working…";

  try {
    const response = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "The assistant request failed.");
    }

    answer.textContent = payload.answer;
    renderEvidence(payload.evidence || []);
    result.hidden = false;
  } catch (error) {
    errorMessage.textContent = error.message || "Unable to reach the local assistant.";
    errorMessage.hidden = false;
  } finally {
    submitButton.disabled = false;
    buttonLabel.textContent = "Ask assistant";
  }
});
