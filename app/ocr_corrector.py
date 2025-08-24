import os
import re
import groq

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"
CORRECTED_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_corrected" # New folder for corrected files
GROQ_API_KEY = "YOUR_GROQ_API_KEY_HERE"

# --- HELPER FUNCTIONS (Same as before) ---
def find_garbled_lines(text):
    suspicious_lines = []
    for i, line in enumerate(text.split('\n')):
        line = line.strip()
        if len(line) < 15 or len(line) > 200:
            continue
        alpha_chars = sum(c.isalpha() for c in line)
        total_chars = len(line)
        if total_chars > 0 and (alpha_chars / total_chars) < 0.7:
            suspicious_lines.append({"line_num": i, "text": line}) # Use 0-based index
    return suspicious_lines

def build_correction_prompt(line_of_text):
    prompt = f"""
    The following line of text was extracted from a historical document using OCR and may contain errors. Please correct the text to make it a coherent English sentence. Respond with ONLY the corrected line of text, without any explanations or introductory phrases.

    Original garbled text: "{line_of_text}"

    Corrected text:
    """
    return prompt

def get_ai_correction(prompt):
    try:
        client = groq.Groq(api_key=GROQ_API_KEY)
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="llama3-8b-8192",
            temperature=0.1
        )
        return chat_completion.choices[0].message.content.strip()
    except Exception as e:
        return f"API Error: {e}"

# --- MAIN WORKFLOW ---
if __name__ == "__main__":
    if GROQ_API_KEY == "YOUR_GROQ_API_KEY_HERE":
        print("ERROR: Please update the GROQ_API_KEY in the script.")
    else:
        # Ensure the output directory exists
        if not os.path.exists(CORRECTED_OUTPUT_DIR):
            os.makedirs(CORRECTED_OUTPUT_DIR)

        filename = "1004_Guide to Taxila by_John_Marshall_1918.txt"
        print(f"--- 🔍 Processing: {filename} for interactive correction ---\n")
        
        try:
            with open(os.path.join(OCR_OUTPUT_DIR, filename), 'r', encoding='utf-8') as f:
                original_lines = f.readlines()

            corrected_lines = list(original_lines) # Create a copy to modify
            
            # Find garbled lines based on their index
            problem_lines = find_garbled_lines("".join(original_lines))

            if not problem_lines:
                print("No suspicious lines found.")
            else:
                print(f"Found {len(problem_lines)} potentially garbled lines.\n")
                for item in problem_lines:
                    line_index = item['line_num']
                    original_line = item['text']

                    print(f"--- Line {line_index + 1} ---")
                    print(f"  Original:      {original_line}")
                    
                    prompt = build_correction_prompt(original_line)
                    suggestion = get_ai_correction(prompt)
                    print(f"  AI Suggestion: {suggestion}")
                    
                    while True:
                        choice = input("Accept (a), Reject (r), or Edit (e)? ").lower()
                        if choice == 'a':
                            corrected_lines[line_index] = suggestion + '\n'
                            break
                        elif choice == 'r':
                            # No change is made, we keep the original
                            break
                        elif choice == 'e':
                            manual_edit = input("  Enter your correction: ")
                            corrected_lines[line_index] = manual_edit + '\n'
                            break
                        else:
                            print("Invalid choice. Please enter 'a', 'r', or 'e'.")
                
                # Save the fully corrected file
                output_path = os.path.join(CORRECTED_OUTPUT_DIR, filename)
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.writelines(corrected_lines)
                print(f"\n✅ Correction complete. Saved new file to:\n{output_path}")

        except Exception as e:
            print(f"An error occurred: {e}")