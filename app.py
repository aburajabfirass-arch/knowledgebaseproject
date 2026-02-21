import os

from botocore.exceptions import ClientError
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
import boto3
from dotenv import load_dotenv


#
# Load environment variables from a .env file if present (optional but convenient in local dev)
#
load_dotenv()


def create_app() -> Flask:
    app = Flask(__name__)

    # IMPORTANT: change this to a strong secret key in your own project
    app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-me-in-production")

    # AWS / Bedrock configuration (you must set these in your environment or .env)
    app.config["AWS_REGION"] = os.environ.get("AWS_REGION", "us-east-1")
    app.config["KNOWLEDGE_BASE_ID"] = os.environ.get("KNOWLEDGE_BASE_ID", "")
    app.config["BEDROCK_MODEL_ARN"] = os.environ.get(
        "BEDROCK_MODEL_ARN",
        "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-3-5-haiku-20241022-v1:0",
    )

    # Create Bedrock Agent Runtime client
    app.bedrock_agent_runtime = boto3.client(
        "bedrock-agent-runtime",
        region_name=app.config["AWS_REGION"],
    )

    @app.route("/health", methods=["GET"])
    def health():
        """
        Lightweight health endpoint to indicate system availability / configuration.
        Does not make an external Bedrock call to stay fast.
        """
        kb_id = app.config["KNOWLEDGE_BASE_ID"]
        model_arn = app.config["BEDROCK_MODEL_ARN"]

        healthy = bool(kb_id and model_arn)

        payload = {
            "status": "ok" if healthy else "misconfigured",
            "hasKnowledgeBaseId": bool(kb_id),
            "hasModelArn": bool(model_arn),
        }

        return jsonify(payload), (200 if healthy else 500)

    @app.route("/", methods=["GET"])
    def index():
        """
        Render the main chat page.
        Conversation history is stored in the Flask session.
        """
        history = session.get("history", [])
        return render_template("chat.html", history=history)

    @app.route("/ask", methods=["POST"])
    def ask():
        """
        Receive a user question, send it to the Bedrock Knowledge Base using
        retrieve_and_generate, and append the answer to the chat history.
        """
        question = request.form.get("question", "").strip()

        if not question:
            return redirect(url_for("index"))

        # Initialize history in session if needed
        history = session.get("history", [])

        # Bedrock generates the session ID on the first call and returns it in the response.
        # We must NOT pass our own session ID on the first request - only reuse the one
        # Bedrock gave us from the previous response for follow-up messages.
        bedrock_session_id = session.get("bedrock_session_id")

        kb_id = app.config["KNOWLEDGE_BASE_ID"]
        model_arn = app.config["BEDROCK_MODEL_ARN"]

        contexts = []

        if not kb_id or not model_arn:
            answer_text = (
                "Backend is not fully configured. Please set KNOWLEDGE_BASE_ID and "
                "BEDROCK_MODEL_ARN environment variables."
            )
        else:
            try:
                api_kwargs = {
                    "input": {"text": question},
                    "retrieveAndGenerateConfiguration": {
                        "type": "KNOWLEDGE_BASE",
                        "knowledgeBaseConfiguration": {
                            "knowledgeBaseId": kb_id,
                            "modelArn": model_arn,
                        },
                    },
                }
                if bedrock_session_id:
                    api_kwargs["sessionId"] = bedrock_session_id

                response = None
                try:
                    response = app.bedrock_agent_runtime.retrieve_and_generate(**api_kwargs)
                except ClientError as e:
                    error_code = e.response.get("Error", {}).get("Code", "")
                    error_msg = e.response.get("Error", {}).get("Message", "")
                    # Stale or invalid session ID (e.g. from before we fixed client-generated IDs)
                    if error_code == "ValidationException" and "is not valid" in (error_msg or ""):
                        session.pop("bedrock_session_id", None)
                        api_kwargs.pop("sessionId", None)
                        response = app.bedrock_agent_runtime.retrieve_and_generate(**api_kwargs)
                    else:
                        raise

                # Store the session ID from Bedrock for follow-up questions in this conversation
                if response.get("sessionId"):
                    session["bedrock_session_id"] = response["sessionId"]

                # The main generated answer text
                answer_text = response.get("output", {}).get("text", "").strip()

                if not answer_text:
                    answer_text = "I could not generate an answer from the knowledge base."

                # Optionally collect retrieved context snippets from citations to show in the UI
                citations = response.get("citations", [])
                for citation in citations:
                    for ref in citation.get("retrievedReferences", []):
                        text = ""
                        content = ref.get("content")
                        if isinstance(content, dict):
                            text = content.get("text", "") or ""
                        elif isinstance(content, str):
                            text = content

                        location = ref.get("location", {})
                        s3_location = location.get("s3Location", {})
                        uri = s3_location.get("uri") or s3_location.get("bucketArn") or ""

                        snippet = text.strip()
                        if snippet:
                            # Keep snippets reasonably short for the UI
                            if len(snippet) > 300:
                                snippet = snippet[:297].rstrip() + "..."

                            if uri:
                                snippet = f"{snippet} (source: {uri})"

                            contexts.append(snippet)

            except Exception as e:
                # In a real app you would log this; for now we show a simple message
                answer_text = f"Error calling Bedrock Knowledge Base: {e}"

        # Append the new Q/A pair to the history
        history.append({"role": "user", "content": question})
        history.append(
            {
                "role": "assistant",
                "content": answer_text,
                "contexts": contexts,
            }
        )
        session["history"] = history

        return redirect(url_for("index"))

    @app.route("/reset", methods=["POST"])
    def reset():
        """
        Clear the current chat history and Bedrock session.
        """
        session.pop("history", None)
        session.pop("bedrock_session_id", None)
        return redirect(url_for("index"))

    return app


if __name__ == "__main__":
    flask_app = create_app()
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    flask_app.run(host="0.0.0.0", port=5000, debug=debug)

