"""amazon_agent: keyword research and brand-first listing drafts for the seller's own Amazon products.

Runs on the seller's PC. Reads only files the seller downloads by hand (Product Opportunity Explorer,
Brand Analytics) and, in later phases, the official SP-API. Never scrapes, never logs in to Seller
Central, never writes to Amazon without the seller's approval.
"""

__version__ = "0.2.0"
AGENT_NAME = "amazon_agent"
