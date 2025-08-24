import os
import re

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"

# --- MAIN WORKFLOW ---
def search_for_quote(quote):
    """
    Searches all .txt files for an exact (case-insensitive) match of the given quote.
    """
    print(f"\n🔍 Searching for quote: \"{quote}\"")

    # Prepare the quote for searching (remove leading/trailing whitespace and lower case)
    search_quote = quote.strip().lower()
    found_matches = []

    for filename in os.listdir(OCR_OUTPUT_DIR):
        if filename.endswith(".txt"):
            try:
                with open(os.path.join(OCR_OUTPUT_DIR, filename), 'r', encoding='utf-8') as f:
                    content = f.read()
                    content_lower = content.lower()

                    # Find all occurrences of the quote in the file
                    for match in re.finditer(re.escape(search_quote), content_lower):
                        start_index = match.start()

                        # Extract a snippet of text around the match for context
                        context_start = max(0, start_index - 100)
                        context_end = min(len(content), start_index + len(quote) + 100)
                        context_snippet = content[context_start:context_end]

                        found_matches.append({
                            "source": filename,
                            "snippet": f"...{context_snippet.strip()}..."
                        })
                        # We break after the first match in a file to avoid too many results from one book
                        break 

            except Exception as e:
                print(f"Could not process {filename}. Error: {e}")

    return found_matches


if __name__ == "__main__":
    user_quote = input("Enter the quote you want to find: ")

    if len(user_quote) < 20:
        print("\nERROR: Please enter a longer, more specific phrase for a better search.")
    else:
        matches = search_for_quote(user_quote)

        if not matches:
            print("\n❌ No matches found for that quote.")
        else:
            print(f"\n✅ Found {len(matches)} match(es):")
            for i, match in enumerate(matches):
                print(f"\n--- Match {i+1} ---")
                print(f"  Source: {match['source']}")
                print(f"  Context: {match['snippet']}")