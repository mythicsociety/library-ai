import os
import re
from ctransformers import AutoModelForCausalLM

# --- CONFIGURATION ---
# This path is now corrected to your actual directory
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"
MODEL_PATH = "D:\\library-ai\\models\\mistral-7b-instruct-v0.2.q4_k_m.gguf"
MAX_CONTEXT_LENGTH = 4096

# --- STEP 1: RETRIEVER (Improved Search Logic) ---
def retrieve_relevant_chunks(question, ocr_dir, max_results=3):
    """
    Searches through all .txt files for the user's query words using partial matching
    and returns the most relevant text chunks with their source.
    """
    print(f"\n🔍 Searching for '{question}' in text files...")
    relevant_chunks = []
    query_words = set(re.findall(r'\b\w{4,}\b', question.lower()))
    print(f"💡 Keywords being searched for: {query_words}")

    for filename in os.listdir(ocr_dir):
        if filename.endswith(".txt"):
            try:
                with open(os.path.join(ocr_dir, filename), 'r', encoding='utf-8') as f:
                    content = f.read()
                    content_lower = content.lower()

                    score = 0
                    matched_words = set()
                    for word in query_words:
                        if word in content_lower:
                            score += 1
                            matched_words.add(word)

                    if score > 0:
                        relevant_chunks.append({
                            "score": score,
                            "source": filename,
                            "text": content
                        })
            except Exception as e:
                print(f"  - ERROR reading {filename}: {e}")

    relevant_chunks.sort(key=lambda x: x["score"], reverse=True)
    print(f"\n✅ Found {len(relevant_chunks)} potentially relevant sources. Selecting top {max_results}.")
    return relevant_chunks[:max_results]


# --- STEP 2: PROMPT CONSTRUCTION ---
def build_prompt(question, chunks):
    """
    Builds a prompt for the LLM to answer the question using only the
    provided context chunks and to cite its sources.
    """
    context_str = ""
    print("\n📚 Assembling sources for the AI:")
    for i, chunk in enumerate(chunks):
        print(f"  - Source [{i+1}]: {chunk['source']} (Relevance: {chunk['score']})")
        context_str += f"--- START OF SOURCE [{i+1}] ---\n"
        context_str += f"Source File: {chunk['source']}\n"
        context_str += f"Content:\n{chunk['text'][:1500]}\n"
        context_str += f"--- END OF SOURCE [{i+1}] ---\n\n"

    prompt = f"""
    <s>[INST] You are a helpful library assistant. Your task is to answer the user's question based *only* on the provided text sources. Do not use any outside knowledge.

    When you form your answer, you MUST cite the sources you used. Cite a source by using the format ``, where X is the source number. For example, if you use information from "SOURCE [1]", you must add `` at the end of that sentence.

    Here are the sources:
    {context_str}

    Here is the user's question:
    "{question}"

    Please provide a clear, concise answer based strictly on the text above, with citations. If the provided text does not contain the answer, state that clearly. [/INST]
    """
    return prompt

# --- STEP 3: GENERATION ---
def generate_answer(prompt):
    """
    Loads the local LLM and generates an answer from the prompt.
    """
    print("\n🧠 Loading local AI model... (This can take several minutes the first time. Please be patient.)")
    llm = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH,
        model_type="mistral",
        context_length=MAX_CONTEXT_LENGTH
    )
    print("✅ Model loaded successfully.")
    print("🤖 Generating answer...")

    # We will stream the output token by token for immediate feedback
    full_response = ""
    for token in llm(prompt, stream=True, max_new_tokens=512, temperature=0.2):
        print(token, end="", flush=True)
        full_response += token
    return full_response

# --- MAIN WORKFLOW ---
if __name__ == "__main__":
    user_question = input("Ask a question about the library: ")

    chunks = retrieve_relevant_chunks(user_question, OCR_OUTPUT_DIR)

    if not chunks:
        print("\nSorry, I couldn't find any documents related to your question.")
    else:
        final_prompt = build_prompt(user_question, chunks)
        print("\n--- Answer ---")
        answer = generate_answer(final_prompt)
        print("\n\n--- End of Answer ---")