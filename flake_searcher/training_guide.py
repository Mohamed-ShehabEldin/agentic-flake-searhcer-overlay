"""In-review assistance. Only counts and user questions can go to the chosen chat model."""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout


def summary(review):
    positives = sum(r["decision"] == "yes" for r in review.rows)
    regions = getattr(review, "editor", None) is not None
    return dict(method="Contours + CNN" if getattr(review, "cascade", False) else
                "neural" if review.neural else review.method.currentText(),
                photos=len(review.rows), confirmed=positives,
                negatives=sum(bool(r["rejected"]) if regions else len(r["rejected"]) for r in review.rows),
                pending=sum(r["decision"] == "pending" for r in review.rows),
                saved=review.saved_model is not None,
                comparison=getattr(review, "last_comparison", None))


def advice(data):
    n, negatives = data["confirmed"], data["negatives"]
    if not n:
        return "Click inside a known target, away from the boundary. Confirm it or skip uncertain photos."
    if data["method"] == "Contours + CNN" and not data["saved"]:
        return ("Choose Review candidates. Keep the targets and reject false matches from several photos. "
                "The classifier can only filter candidates that passed the colour and shape checks.")
    if data["method"] == "neural" and not negatives:
        return "Confirm bare substrate as a non-target. Add examples of similar flakes that you want to reject."
    if n < 2:
        return "Confirm another independent photo at the same objective. Then review the adapted suggestions."
    if data["saved"]:
        return "Test on an unseen target and on a blank field using Find. Keep your previous version for comparison."
    scores = data.get("comparison")
    if data["method"] != "neural" and scores:
        best = max(scores, key=lambda k: (scores[k]["hits"], -scores[k]["regions"]))
        n = scores[best].get("targets", n)
        return (f"Try {best} first. It located {scores[best]['hits']} of {n} chosen points "
                "in held-out photos. Ties favour fewer regions to review. Check the extra detections manually.")
    if data["method"] != "neural":
        return "Use Compare methods. Look for high held-out hits, then check the extra detections on blank fields."
    return "Check the labels, train a separate .h5 version and test it on independent photos and blanks."


def coach(review, agent):
    data = summary(review)
    agent.training_summary = data
    dialog = QDialog(review)
    dialog.setWindowTitle("Training help")
    dialog.setMinimumWidth(430)
    form = QVBoxLayout(dialog)
    counts = f"{data['confirmed']} confirmed · {data['negatives']} negatives · {data['pending']} pending"
    if getattr(review, "editor", None) is not None:
        counts = f"Photos with flakes {data['confirmed']} · Photos with non-targets {data['negatives']}"
    form.addWidget(QLabel(counts))
    answer = QLabel(advice(data))
    answer.setTextFormat(Qt.PlainText)
    answer.setWordWrap(True)
    form.addWidget(answer)
    field = QLineEdit()
    field.setPlaceholderText("Ask about these results…")
    form.addWidget(field)
    ask = QPushButton("Ask " + agent.provider.currentText())
    form.addWidget(ask)
    note = QLabel("Uses the same assistant and chat. Shares your question and summary counts with it. "
                  "No photo, label locations or file names are attached. Only you change the labels.")
    note.setWordWrap(True)
    form.addWidget(note)
    close = QPushButton("Back to review")
    close.clicked.connect(dialog.reject)
    form.addWidget(close)

    def respond():
        question = field.text().strip()
        if not question:
            return
        if agent.provider.currentIndex() == 0:
            text = question.lower()
            if "negative" in text or "background" in text:
                answer.setText("Use clean substrate and confusing non-targets from the same optics. Avoid the target boundary.")
            elif "method" in text or "model" in text:
                answer.setText("Try RGB with fixed lighting, contrast for light shifts, contours to filter shapes or a network with negative patches.")
            else:
                answer.setText(advice(data))
            return
        if agent.turn or agent.native.busy or agent.native.realtime:
            answer.setText("Wait for the pending reply in Agent before asking another question.")
            return
        if not agent.can_talk() or agent.transport.job:
            answer.setText("Connect your provider in Agent first. " + advice(data))
            return
        ask.setEnabled(False)
        field.clear()
        agent.training_answer = done
        answer.setText("Waiting for your assistant…")
        if agent.native_mode.isChecked():
            import json
            agent.line("You", question)
            agent.native.ask("Training review. Advice only. Summary of confirmed data " +
                             json.dumps(data, ensure_ascii=False) + "\nQuestion " + question,
                             observation=True)
        else:
            agent.history.append({"user": "Training question. Give advice only, no action. " + question})
            agent.ask()

    def done(message):
        answer.setText(message[:900])
        ask.setEnabled(True)

    ask.clicked.connect(respond)
    dialog.exec_()
    if agent.training_answer is done:
        agent.training_answer = None
        if agent.native_mode.isChecked():
            agent.native.cancel_reply()
        else:
            agent.cancel()
    dialog.deleteLater()
