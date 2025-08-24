import os
import spacy
import requests
import time

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"

# --- NEW: WIKIDATA LINKING FUNCTION ---
def get_wikidata_id(entity_text, entity_label):
    """
    Searches Wikidata for an entity and returns its ID and description if found.
    """
    # We're primarily interested in people and places for now
    if entity_label not in ["PERSON", "GPE", "LOC", "ORG"]:
        return None, None

    url = 'https://www.wikidata.org/w/api.php'
    params = {
        'action': 'wbsearchentities',
        'format': 'json',
        'language': 'en',
        'search': entity_text
    }

    try:
        response = requests.get(url, params=params)
        data = response.json()
        if data.get("search"):
            # Return the ID and description of the very first result
            first_result = data["search"][0]
            return first_result.get("id"), first_result.get("description")
    except Exception as e:
        print(f"  - Wikidata API Error: {e}")
        return None, None
    return None, None


# --- MAIN WORKFLOW ---
def process_and_link_entities():
    """
    Loads spaCy, finds entities in text files, and links them to Wikidata.
    """
    print("🧠 Loading spaCy NLP model...")
    nlp = spacy.load("en_core_web_sm")
    print("✅ Model loaded successfully.")

    # Let's process just the Guide to Taxila, since we know it has good entities
    filename = "1004_Guide to Taxila by_John_Marshall_1918.txt"
    print(f"\n--- 🔍 Processing: {filename} ---")

    try:
        with open(os.path.join(OCR_OUTPUT_DIR, filename), 'r', encoding='utf-8') as f:
            text_to_process = f.read(5000)

        doc = nlp(text_to_process)

        print("\n✨ Linking Found Entities to Wikidata:")
        for ent in doc.ents:
            entity_text = ent.text.strip()
            entity_label = ent.label_

            # Only process entities that are likely to be interesting
            if entity_label in ["PERSON", "GPE", "LOC", "ORG"]:
                print(f"  - Found: '{entity_text}' ({entity_label})")

                # Call our new function to get the Wikidata ID
                wikidata_id, description = get_wikidata_id(entity_text, entity_label)

                if wikidata_id:
                    print(f"    ✔️ Linked: {wikidata_id} - {description}")
                else:
                    print(f"    ❌ Not found on Wikidata.")

                # Be polite to the API - wait a moment between requests
                time.sleep(0.5) 

    except Exception as e:
        print(f"Could not process {filename}. Error: {e}")


if __name__ == "__main__":
    process_and_link_entities()