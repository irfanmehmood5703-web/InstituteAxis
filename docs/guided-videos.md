# Guided Videos

The workspace sidebar and Help Center link to `/workspace/how-to/videos`.
The landing page shows playlist names and four starting lessons. A submitted
search and the suggestions that appear while typing use the same local index.
No search query, school data, or account identifier is passed to YouTube.
Links open directly on YouTube. Closely related results are labelled separately
when no exact lesson is indexed. The regular Search button also works without
JavaScript.

To add a lesson, first confirm that it is public on the InstituteAxis channel
and appears in the relevant public training playlist. Append its video ID, one
tab and its displayed title to that playlist in `guided_videos.tsv`. Add task
wording in `ALIASES` in `guided_videos.py` when the title alone will not match
the likely search. Do not include Studio links, unpublished videos, private
links, or unrelated channel playlists. Update the catalogue through the normal
tested release process after publication; no YouTube API key is required.

Run `python -m unittest tests.test_guided_videos tests.test_how_to` after edits.
