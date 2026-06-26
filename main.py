import os
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from agent.sql_agent import build_agent

load_dotenv()
console = Console()

def main():
    if not os.getenv("GROQ_API_KEY") or os.getenv("GROQ_API_KEY") == "gsk_your_api_key_here":
        console.print("[red]GROQ_API_KEY not set![/red]")
        console.print("Edit [bold].env[/bold] and set your key from https://console.groq.com")
        return

    console.print(Panel.fit(
        "[bold yellow]Olist SQL Agent[/bold yellow]\n"
        "[dim]LangGraph + Groq + PostgreSQL[/dim]\n"
        "Ask questions about the Brazilian e-commerce dataset.\n"
        "Type [bold]exit[/bold] to quit.",
        border_style="blue",
    ))

    agent = build_agent()
    config = {"configurable": {"thread_id": "1"}}

    while True:
        try:
            question = console.input("\n[bold green]> [/bold green]").strip()
            if not question:
                continue
            if question.lower() in ("exit", "quit"):
                console.print("[yellow]Bye![/yellow]")
                break

            with console.status("[bold cyan]Thinking...[/bold cyan]", spinner="dots"):
                result = agent.invoke(
                    {"messages": [{"role": "user", "content": question}]},
                    config=config,
                )
            answer = result["messages"][-1].content
            console.print(Panel(answer, border_style="green"))

        except KeyboardInterrupt:
            console.print("\n[yellow]Bye![/yellow]")
            break
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")

if __name__ == "__main__":
    main()
