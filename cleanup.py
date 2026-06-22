import os
import re
import shutil

source_opic = r"c:\opic_program"
source_android = r"c:\Users\lee20\AndroidStudioProjects\OpicLive"

target_dir = r"c:\my_portpolio\github_upload_prep"
target_opic = os.path.join(target_dir, "opic_program_portfolio")
target_android = os.path.join(target_dir, "OpicLive_portfolio")

# Folders to exclude from copying
ignore_dirs = {
    '.git', '.venv-live', '.venv-demucs', '__pycache__', 
    'avatar_pipeline', 'build', '.gradle', '.idea', '.kotlin',
    'legacy', 'old', 'separated', 'UI_ref', 'image_ref', 'voice_ref', 'android'
}

# Files to exclude entirely
ignore_extensions = ('.md', '.txt', '.png', '.jpg', '.jpeg', '.webp', '.wav', '.mp3')
ignore_files = {
    'gcp_service_account_key.json', 'drive_key.json', 'firebase_key.json', 'opic_old_backup.txt', 'local.properties',
    # Unrelated .py scripts
    'extract_gemini_share.py', 'parse.py', 'parse_back.py', 'parse_log.py', 'parse_print.py', 'parse_raw.py', 'search.py',
    'test_direct.py', 'test_firestore.py', 'test_gen.py', 'test_payload.py', 'test_payload2.py', 'test_websocket.py', 'test_websocket_loop.py',
    'smoke_next.py', 'smoke_question_audio.py', 'smoke_report.py', 'smoke_rescue_text.py', 'smoke_ws.py'
}

replacements = [
    (re.compile(r'xotlr303!'), 'YOUR_PASSWORD_HERE'),
    (re.compile(r'gs://opic_avatar[/\w.-]*'), 'YOUR_CLOUD_URL'),
    (re.compile(r'https://storage\.googleapis\.com/opic_avatar[/\w.-]*'), 'YOUR_CLOUD_URL'),
    (re.compile(r'project=gen-lang-client-[0-9]+'), 'project=YOUR_PROJECT_ID'),
    (re.compile(r'127\.0\.0\.1:8000|127\.0\.0\.1:8501'), 'YOUR_SERVER_IP:PORT'),
    (re.compile(r'원영'), 'Teacher A'),
    (re.compile(r'카리나'), 'Teacher B'),
    (re.compile(r'권은비'), 'Teacher C'),
    (re.compile(r'wonyoung', re.IGNORECASE), 'teacher_a'),
    (re.compile(r'karina[0-9]*', re.IGNORECASE), 'teacher_b'),
    (re.compile(r'kwoneunbi|eunbi', re.IGNORECASE), 'teacher_c'),
]

def copy_and_mask(src, dst):
    if not os.path.exists(dst):
        os.makedirs(dst)
    
    for item in os.listdir(src):
        src_path = os.path.join(src, item)
        dst_path = os.path.join(dst, item)
        
        if os.path.isdir(src_path):
            if item in ignore_dirs:
                continue
            copy_and_mask(src_path, dst_path)
        else:
            if item in ignore_files or item.endswith(ignore_extensions):
                continue
            
            # Allow some necessary text files like .env.example
            if item.endswith(('.py', '.kt', '.env', '.xml', '.json', '.kts', '.properties', '.yaml', '.yml', '.ts', '.js', '.html', '.example')):
                try:
                    with open(src_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                except UnicodeDecodeError:
                    shutil.copy2(src_path, dst_path)
                    continue
                
                new_content = content
                for pattern, repl in replacements:
                    new_content = pattern.sub(repl, new_content)
                
                with open(dst_path, 'w', encoding='utf-8') as f:
                    f.write(new_content)
            else:
                shutil.copy2(src_path, dst_path)

if __name__ == '__main__':
    print("Starting clean copy and mask process...")
    # Clean target folders if they exist
    if os.path.exists(target_opic): shutil.rmtree(target_opic)
    if os.path.exists(target_android): shutil.rmtree(target_android)
    
    copy_and_mask(source_opic, target_opic)
    copy_and_mask(source_android, target_android)
    print("Process complete! All files have been safely copied and masked.")
