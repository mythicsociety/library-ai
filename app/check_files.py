import os

# The exact path you provided
OCR_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out"

print(f"--- Checking Directory Access ---")
print(f"Checking path: {OCR_DIR}")

if not os.path.isdir(OCR_DIR):
    print(f"\nERROR: The path is not a valid directory.")
else:
    print(f"\nSUCCESS: The path is a valid directory.")

    try:
        all_files = os.listdir(OCR_DIR)
        print(f"Found {len(all_files)} total items in the directory.")

        txt_files = [f for f in all_files if f.endswith(".txt")]

        if not txt_files:
            print("\nERROR: Found 0 files ending with .txt")
        else:
            print(f"\nSUCCESS: Found {len(txt_files)} files ending with .txt")
            print("Listing the first 10:")
            for i, filename in enumerate(txt_files[:10]):
                print(f"  {i+1}: {filename}")

    except Exception as e:
        print(f"\nERROR: Could not list files in the directory. Reason: {e}")

print("\n--- Check Complete ---")