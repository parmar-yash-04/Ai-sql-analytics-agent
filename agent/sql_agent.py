import os
from typing import Any, Literal

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_community.utilities import SQLDatabase
from langchain_community.tools.sql_database.tool import QuerySQLDatabaseTool
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.checkpoint.memory import MemorySaver
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage
from langchain_core.tools import tool

load_dotenv()

DB_URI = (
    f"postgresql+psycopg2://{os.getenv('DB_USER', 'postgres')}:{os.getenv('DB_PASS', 'postgres')}@"
    f"{os.getenv('DB_HOST', 'localhost')}:{os.getenv('DB_PORT', 5432)}/{os.getenv('DB_NAME', 'olist_db')}"
)

def get_db() -> SQLDatabase:
    return SQLDatabase.from_uri(DB_URI, sample_rows_in_table_info=3)

def get_llm() -> ChatGroq:
    return ChatGroq(
        model="llama-3.3-70b-versatile",
        temperature=0,
        groq_api_key=os.getenv("GROQ_API_KEY"),
    )

SYSTEM_PROMPT = """You are a Brazilian e-commerce SQL expert for the Olist dataset.

## Database Schema

### customers
Columns: customer_id, customer_unique_id, customer_zip_code_prefix, customer_city, customer_state
PK: customer_id. Links to orders via customer_id.

### orders
Columns: order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at, order_delivered_carrier_date, order_delivered_customer_date, order_estimated_delivery_date
PK: order_id. Links to customers, order_items, order_payments, order_reviews.

### order_items
Columns: order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, freight_value
PK: (order_id, order_item_id). NOTE: 1 row = 1 item. No quantity column. Item count = COUNT(*). Revenue = SUM(price) or SUM(price + freight_value).

### order_payments
Columns: order_id, payment_sequential, payment_type, payment_installments, payment_value
PK: (order_id, payment_sequential). payment_type values: credit_card, boleto, voucher, debit_card, not_defined.

### order_reviews
Columns: review_id, order_id, review_score (1-5), review_comment_title, review_comment_message, review_creation_date, review_answer_timestamp
PK: (review_id, order_id).

### products
Columns: product_id, product_category_name (Portuguese), product_name_lenght, product_description_lenght, product_photos_qty, product_weight_g, product_length_cm, product_height_cm, product_width_cm
PK: product_id.

### sellers
Columns: seller_id, seller_zip_code_prefix, seller_city, seller_state
PK: seller_id.

### geolocation
Columns: geolocation_zip_code_prefix, geolocation_lat, geolocation_lng, geolocation_city, geolocation_state
Multiple rows per zip code.

### product_category_name_translation
Columns: product_category_name, product_category_name_english
Maps Portuguese category names to English.

## Key Relationships
- orders → customers (customer_id)
- order_items → orders (order_id)
- order_items → products (product_id) — note: some product_ids are missing from products table, use LEFT JOIN
- order_items → sellers (seller_id)
- order_payments → orders (order_id)
- order_reviews → orders (order_id)
- products → product_category_name_translation (product_category_name)

## Common Query Patterns
- Total sales revenue: SELECT SUM(oi.price) FROM order_items oi JOIN orders o ON oi.order_id = o.order_id WHERE ...
- Items sold count: SELECT COUNT(*) FROM order_items ...
- Delivery time (days): SELECT o.order_id, EXTRACT(DAY FROM (o.order_delivered_customer_date - o.order_purchase_timestamp)) FROM orders o WHERE ...
- Average review score: SELECT AVG(r.review_score) FROM order_reviews r ...
- Top products: GROUP BY product_id on order_items, COUNT(*) or SUM(price)
- Top categories: JOIN order_items → products → product_category_name_translation, GROUP BY product_category_name_english

## Rules
- ONLY generate SELECT queries. Never INSERT, UPDATE, DELETE, DROP, or ALTER.
- Use clear aliases for readability.
- For currency, show in R$ (BRL).
- When ordering, always specify ASC or DESC.
- When joining order_items to products, use LEFT JOIN (some product_ids are missing).
- Use DATE_TRUNC for monthly/quarterly grouping.
- Use EXTRACT(YEAR FROM timestamp) for yearly filtering."""

query_tool_instance = None

def execute_query(query: str) -> str:
    """Execute a SQL SELECT query and return the result."""
    global query_tool_instance
    if query_tool_instance is None:
        query_tool_instance = QuerySQLDatabaseTool(db=get_db())
    return query_tool_instance.invoke(query)

sql_tool = tool(execute_query)

def build_agent() -> Any:
    llm = get_llm()

    def call_model(state: MessagesState) -> dict:
        messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
        response = llm.bind_tools([sql_tool]).invoke(messages)
        return {"messages": [response]}

    def should_continue(state: MessagesState) -> Literal["tools", "respond"]:
        last_msg = state["messages"][-1]
        return "tools" if hasattr(last_msg, "tool_calls") and last_msg.tool_calls else "respond"

    def run_tools(state: MessagesState) -> dict:
        last_msg = state["messages"][-1]
        results = []
        for tc in last_msg.tool_calls:
            result = execute_query(tc["args"]["query"])
            results.append(ToolMessage(content=result, tool_call_id=tc["id"]))
        return {"messages": results}

    def respond(state: MessagesState) -> dict:
        sql_result = ""
        sql_query = ""
        user_question = ""

        for msg in reversed(state["messages"]):
            if isinstance(msg, ToolMessage) and not sql_result:
                sql_result = msg.content
            if isinstance(msg, AIMessage) and msg.tool_calls and not sql_query:
                sql_query = msg.tool_calls[0]["args"].get("query", "")

        for msg in state["messages"]:
            if isinstance(msg, HumanMessage):
                user_question = msg.content
                break

        prompt = f"""Given this user question: "{user_question}"

The SQL query executed was: {sql_query}

The raw result from the database is: {sql_result}

Provide a clear, natural language answer. Format numbers nicely.
If the result is empty, say so. Use R$ for currency values."""
        response = llm.invoke([HumanMessage(content=prompt)])
        return {"messages": [response]}

    workflow = StateGraph(MessagesState)
    workflow.add_node("agent", call_model)
    workflow.add_node("tools", run_tools)
    workflow.add_node("respond", respond)

    workflow.add_edge(START, "agent")
    workflow.add_conditional_edges("agent", should_continue, {"tools": "tools", "respond": "respond"})
    workflow.add_edge("tools", "respond")
    workflow.add_edge("respond", END)

    return workflow.compile(checkpointer=MemorySaver())

def ask(question: str, config: dict | None = None) -> str:
    if config is None:
        config = {"configurable": {"thread_id": "1"}}
    agent = build_agent()
    result = agent.invoke({"messages": [HumanMessage(content=question)]}, config=config)
    return result["messages"][-1].content

if __name__ == "__main__":
    print(ask("Show me the top 5 best-selling product categories by quantity"))
