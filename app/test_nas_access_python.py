import os
from pathlib import Path
import time

def main():
    """Tests basic file system operations on a hardcoded network path."""
    
    # The exact NAS folder path is now hardcoded here
    nas_path_str = r"\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk\English\test_batch_nas"
    
    print(f"--- Starting Python NAS Access Test ---")
    
    try:
        # Use Pathlib to handle the path
        target_path = Path(nas_path_str)
        print(f"Testing path: {target_path}")

        # 1. Check if the path exists
        if not target_path.exists():
            print(f"❌ FAILURE: The path does not exist or is not accessible.")
            return

        print(f"✅ SUCCESS: Path exists.")

        # 2. Try to list contents
        print("\nListing top 5 items in the directory:")
        items = list(target_path.iterdir())
        for item in items[:5]:
            print(f"  - {'[DIR]' if item.is_dir() else '[FILE]'} {item.name}")
        if not items:
            print("  (Directory is empty or no items found)")
        print(f"✅ SUCCESS: Directory listing seems to work.")

        # 3. Try to write a file
        test_file = target_path / f"python_test_write_{int(time.time())}.txt"
        print(f"\nAttempting to write a test file: {test_file.name}")
        test_content = f"This is a test file written by Python at {time.ctime()}."
        test_file.write_text(test_content)
        print(f"✅ SUCCESS: File written successfully.")

        # 4. Try to read the file
        print(f"Attempting to read the test file...")
        read_content = test_file.read_text()
        assert test_content == read_content
        print(f"✅ SUCCESS: File read back correctly.")

        # 5. Clean up the file
        print(f"Attempting to delete the test file...")
        test_file.unlink()
        print(f"✅ SUCCESS: Test file deleted.")

        print("\n--- ✅ ALL PYTHON TESTS PASSED! ---")

    except Exception as e:
        print(f"\n--- ❌ TEST FAILED ---")
        print(f"An error occurred: {e}")
        # Ensure cleanup if file was created before failure
        if 'test_file' in locals() and test_file.exists():
            test_file.unlink()
            print("Cleaned up created test file.")

if __name__ == "__main__":
    main()