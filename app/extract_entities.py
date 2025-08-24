import os
import spacy
import time

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"

# --- MAIN WORKFLOW ---
def find_entities_in_books():
    """
    Loads a spaCy model and processes text files to find named entities.
    """
    print("🧠 Loading spaCy NLP model (en_core_web_sm)...")
    try:
        # This loads the small English model we downloaded
        nlp = spacy.load("en_core_web_sm")
        print("✅ Model loaded successfully.")
    except OSError:
        print("\nERROR: Could not find spaCy model.")
        print("Please run: python -m spacy download en_core_web_sm")
        return

    # We will process a few files as a test
    files_to_process = [f for f in os.listdir(OCR_OUTPUT_DIR) if f.endswith(".txt")]

    for filename in files_to_process[:5]: # Let's start with the first 5 files
        print(f"\n--- 🔍 Processing: {filename} ---")
        try:
            with open(os.path.join(OCR_OUTPUT_DIR, filename), 'r', encoding='utf-8') as f:
                # We'll process the first 5000 characters to keep it fast for this test
                text_to_process = f.read(5000)

            # Process the text with spaCy
            doc = nlp(text_to_process)

            print("✨ Found Entities:")
            found_entities = False
            for ent in doc.ents:
                # Print the text and its label (e.g., PERSON, GPE for location, DATE)
                print(f"  - {ent.text.strip()} ({ent.label_})")
                found_entities = True

            if not found_entities:
                print("  - No entities found in the first 5000 characters.")

        except Exception as e:
            print(f"Could not process {filename}. Error: {e}")

if __name__ == "__main__":
    find_entities_in_books()