#!/usr/bin/env python3
"""
Helper script to list AWS Bedrock Knowledge Bases and find the ID for a given name.
Usage: python list_knowledge_bases.py [search_term]
"""
import os
import sys
import boto3
from dotenv import load_dotenv

load_dotenv()
region = os.environ.get("AWS_REGION", "us-east-1")
search_term = sys.argv[1] if len(sys.argv) > 1 else None

client = boto3.client("bedrock-agent", region_name=region)

print(f"Listing Knowledge Bases in {region}...\n")

paginator = client.get_paginator("list_knowledge_bases")
for page in paginator.paginate():
    for kb in page.get("knowledgeBaseSummaries", []):
        kb_id = kb.get("knowledgeBaseId", "")
        name = kb.get("name", "")
        status = kb.get("status", "")
        desc = kb.get("description", "")[:60] + "..." if len(kb.get("description", "")) > 60 else kb.get("description", "")

        if search_term:
            if search_term.lower() in (name or "").lower() or search_term.lower() in (desc or "").lower():
                print(f"  Match found!")
                print(f"  ID:          {kb_id}")
                print(f"  Name:        {name}")
                print(f"  Status:      {status}")
                print(f"\n  Add to your .env:  KNOWLEDGE_BASE_ID={kb_id}")
                sys.exit(0)
        else:
            print(f"  ID: {kb_id:<30}  Name: {name}  Status: {status}")

if search_term:
    print(f"No Knowledge Base found matching '{search_term}'")
else:
    print(f"\nRun with a search term: python list_knowledge_bases.py 'knowledge-base-quick-start'")
