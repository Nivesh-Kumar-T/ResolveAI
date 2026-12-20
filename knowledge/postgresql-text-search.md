# PostgreSQL full-text index notes

Based on PostgreSQL 16 documentation, section 12.9, Preferred Index Types for Text Search.
Source: https://www.postgresql.org/docs/16/textsearch-indexes.html

PostgreSQL supports both GIN and GiST indexes for text retrieval. GIN maps each normalized
term to references to matching records. This is generally the recommended index for full-text
search, especially when users frequently search several terms together. The indexed column
uses the tsvector data type. GiST represents the terms in a compressed signature, so candidate
matches may require a subsequent check against the original row.

Copyright 1996-2026 The PostgreSQL Global Development Group; portions copyright 1994 Regents
of the University of California. PostgreSQL License: https://www.postgresql.org/about/licence/
This is an original summary of the public documentation. The accompanying LICENSE-postgresql.txt
records the upstream license.
