import os
import time
import sys
import re
from pathlib import Path

from rich.console import Console
from rich.prompt import Prompt
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from playwright.sync_api import sync_playwright
import fitz  # PyMuPDF

console = Console()

def get_input_url(doc_name: str) -> str:
    input_file = Path(f"inputs/{doc_name}.txt")
    if input_file.exists():
        with open(input_file, "r") as f:
            content = f.read().strip()
            if content:
                console.print(f"[green]Found URL for '{doc_name}' in inputs folder.[/green]")
                return content
    
    url = Prompt.ask(f"[bold cyan]Please enter the Google Docs URL for '{doc_name}'[/bold cyan]")
    return url

def extract_doc_id(url: str) -> str:
    match = re.search(r"/document/d/([a-zA-Z0-9_-]+)", url)
    if match:
        return match.group(1)
    return ""

def download_pdf(url: str, doc_name: str):
    doc_id = extract_doc_id(url)
    if not doc_id:
        console.print("[red]Invalid Google Docs URL. Could not extract Document ID.[/red]")
        sys.exit(1)
    
    export_url = f"https://docs.google.com/document/d/{doc_id}/export?format=pdf"
    
    env_dir = Path("env")
    if not env_dir.exists():
        env_dir.mkdir(exist_ok=True)
    
    user_data_dir = env_dir / "playwright_profile"
    
    pdf_path = Path(f"results/{doc_name}/{doc_name}_original.pdf")
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    
    with sync_playwright() as p:
        console.print("[yellow]Launching browser to access Google Docs...[/yellow]")
        # Launch browser to access the document
        browser = p.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=True,  # No manual login required
            viewport={"width": 1280, "height": 800}
        )
        
        page = browser.new_page()
        page.goto(url)
        
        # Check if the document is public
        # Google Docs redirects to accounts.google.com if private
        if "accounts.google.com" in page.url or "ServiceLogin" in page.url:
            console.print(Panel(
                "[bold red]Access Denied![/bold red]\n"
                "The document is not public.\n"
                "Please make the Google Doc public (Anyone with the link can view) and try again.",
                title="Google Docs Access", border_style="red"
            ))
            browser.close()
            sys.exit(1)
        else:
            console.print("[green]Document is accessible (public).[/green]")
            
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            transient=True,
        ) as progress:
            progress.add_task(description="Downloading PDF export...", total=None)
            
            # Navigate to export URL
            # Playwright handles file downloads through expect_download
            with page.expect_download() as download_info:
                page.evaluate(f"window.location.href = '{export_url}'")
            
            download = download_info.value
            download.save_as(pdf_path)
            
        browser.close()
        return pdf_path

def convert_to_images_pdf(input_pdf_path: Path, doc_name: str) -> tuple[Path, list[Path]]:
    final_pdf_path = Path(f"results/{doc_name}/{doc_name}.pdf")
    image_paths = []
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        transient=True,
    ) as progress:
        task = progress.add_task(description="Processing PDF into 800px width images...", total=None)
        
        try:
            doc = fitz.open(input_pdf_path)
            out_pdf = fitz.open()  # New empty PDF
            
            for page_num in range(len(doc)):
                page = doc.load_page(page_num)
                
                # Calculate scale for exactly 800px width
                rect = page.rect
                zoom = 1000.0 / rect.width
                mat = fitz.Matrix(zoom, zoom)
                
                # High res render (if needed more, use 2x zoom and scale down later, but native zoom is fine)
                pix = page.get_pixmap(matrix=mat, alpha=False)
                
                img_bytes = pix.tobytes("jpeg")
                
                # Save individual image
                img_path = Path(f"results/{doc_name}/{doc_name}_page_{page_num + 1}.jpg")
                with open(img_path, "wb") as f:
                    f.write(img_bytes)
                image_paths.append(img_path)
                
                # New pdf page with exactly pixel size
                img_width = pix.width
                img_height = pix.height
                out_page = out_pdf.new_page(width=img_width, height=img_height)
                
                # Insert image mapping directly bounding box
                out_page.insert_image(out_page.rect, stream=img_bytes)
                
            out_pdf.save(final_pdf_path)
            out_pdf.close()
            doc.close()
        except Exception as e:
            console.print(f"[red]Error during image conversion: {e}[/red]")
            sys.exit(1)
            
    # Clean up native PDF
    if input_pdf_path.exists():
        input_pdf_path.unlink()
        
    return final_pdf_path, image_paths

def get_credentials():
    creds = {}
    cred_file = Path("credentials.txt")
    if cred_file.exists():
        with open(cred_file, "r") as f:
            for line in f:
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    creds[k] = v
    return creds

def automate_forum_post(doc_name: str, images_paths: list[Path]):
    creds = get_credentials()
    username = creds.get("username", "")
    password = creds.get("password", "")
    
    if not username or not password:
        console.print("[red]Credentials not found in credentials.txt. Please enter them.[/red]")
        sys.exit(1)
        
    forum_url = Prompt.ask(
        "\n[bold cyan]Enter the forum post URL (Press enter to use default)[/bold cyan]", 
        default="https://scele.cs.ui.ac.id/mod/forum/post.php?post=&postformat=0&subject=Re%3A+IS+-+2306152494+-+Andrew+Devito+Aryo+-+PT+Lingkaran+Sosial+Indonesia&reply=532648&sesskey=URRXQUlxgR#mformforum"
    )
    message_text = Prompt.ask("[bold cyan]Enter the text to post to the forum[/bold cyan]")
    
    with sync_playwright() as p:
        console.print("[yellow]Launching browser for Scele...[/yellow]")
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        
        console.print("[yellow]Logging into Scele...[/yellow]")
        page.goto("https://scele.cs.ui.ac.id/login/index.php")
        if page.locator("#username").count() > 0:
            page.fill("#username", username)
            page.fill("#password", password)
            page.click("#loginbtn")
            page.wait_for_load_state("networkidle")
        
        console.print("[yellow]Navigating to forum URL...[/yellow]")
        try:
            page.goto(forum_url)
            page.wait_for_load_state("networkidle")
        except Exception as e:
            console.print(f"[red]Failed to navigate to the forum post: {e}[/red]")
            return
            
        console.print("[yellow]Filling message text...[/yellow]")
        frame = page.frame_locator("#id_message_ifr")
        bold_html = f"<b>{message_text}</b>"
        frame.locator("body").evaluate(f"(body) => body.innerHTML = '{bold_html}'")
        
        console.print(f"[yellow]Uploading {len(images_paths)} images...[/yellow]")
        
        page.evaluate('''
            let input = document.createElement('input');
            input.type = 'file';
            input.multiple = true;
            input.id = 'pw-upload';
            input.style.display = 'none';
            document.body.appendChild(input);
        ''')
        
        str_paths = [str(p.absolute()) for p in images_paths]
        page.locator("#pw-upload").set_input_files(str_paths)
        
        page.evaluate('''
            const input = document.getElementById('pw-upload');
            let dropzone = document.querySelector('.fm-empty-container') || document.querySelector('.dndupload-message') || document.querySelector('.filemanager');
            
            if (dropzone) {
                const dt = new DataTransfer();
                for (let i = 0; i < input.files.length; i++) {
                    dt.items.add(input.files[i]);
                }
                const dropEvent = new DragEvent('drop', {
                    bubbles: true,
                    cancelable: true,
                    dataTransfer: dt
                });
                dropzone.dispatchEvent(dropEvent);
            }
        ''')
        
        console.print("[yellow]Waiting for 1 second...[/yellow]")
        time.sleep(1)
        
        console.print("[yellow]Submitting post...[/yellow]")
        page.click("#id_submitbutton")
        
        page.wait_for_timeout(3000)
        
        browser.close()
        console.print("[bold green]Forum post automated successfully![/bold green]")

def main():
    console.print(Panel.fit("[bold blue]Google Docs to Image PDF Converter[/bold blue]", border_style="blue"))
    
    inputs_dir = Path("inputs")
    results_dir = Path("results")
    inputs_dir.mkdir(exist_ok=True)
    results_dir.mkdir(exist_ok=True)
    
    doc_name = Prompt.ask("[bold cyan]Enter the input link file name (e.g., log1)[/bold cyan]")
    if not doc_name:
        console.print("[red]Name cannot be empty.[/red]")
        sys.exit(1)
        
    url = get_input_url(doc_name)
    
    console.print(f"\n[bold]Processing document:[/bold] {doc_name}")
    console.print(f"[bold]URL:[/bold] {url}\n")
    
    original_pdf_path = download_pdf(url, doc_name)
    final_pdf_path, image_paths = convert_to_images_pdf(original_pdf_path, doc_name)
    
    console.print(f"[bold green]✔ Success![/bold green] Results saved to: [yellow]{final_pdf_path.absolute()}[/yellow]")
    
    do_forum = Prompt.ask("\n[bold cyan]Do you want to upload these images and post to Scele forum?[/bold cyan]", choices=["y", "n"], default="y")
    if do_forum == "y":
        automate_forum_post(doc_name, image_paths)

if __name__ == "__main__":
    main()
