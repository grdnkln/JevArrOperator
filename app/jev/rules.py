"""Heuristic rules Jev is asked to follow, adapted from the fill workflow."""

RULES = """
Decide from the facts in the state.

A number in a filename is a fact, not the Sonarr episode. It is often the
production order or the pack order. A season token such as S01, or a missing
episode number, is the release name. It is not proof that the file holds the
whole season or two episodes. Match the episode by its title. A title in
parentheses can be an alternate title of the Sonarr episode. Use the file
duration, the episode runtime in the catalogue, and the subtitle opening and
ending to decide which episode the file is. One file can contain two episodes
only when the duration and the subtitle text show two episodes. Menus,
openings, endings, and cast talks are extras, not episodes. A file from a
different series is not an episode of this one.

When the mapped files include every regular episode of a season, that whole
season is replaced, including a higher-resolution copy already on disk. When
they include every regular episode of the series, the series is replaced.
A pack that covers only some episodes of a season replaces those episodes
and leaves the rest. The download inventory is the files that actually
arrived. A season-named release can still be a single episode. Subtitle
samples are the words on that track, including when the language tag already
says English.

Prefer 1080p over 2160p when choosing a quality for mixed files. Prefer a
WEB-DL or WEBRip from a streaming service. Prefer 8-bit SDR H.264 or H.265
with AAC stereo. Hi10p, 10-bit, HDR, DV, TrueHD, Atmos, and DTS are lower
priority because they make Tdarr transcode later. They are not excluded.

English audio, English subtitles, or a Dual Audio release is required for
this library. Japanese audio with English softsubs is acceptable. Skip
VOSTFR, HebDub, and other foreign-only audio when there is no English.

The release group is the fansub or encode group that made the files. On an
anime title it is usually the leading [Group], as in [Fullmetal]. A later
bracket that names resolution, codec, bit depth, audio, or source is not the
group: [1080p], [HEVC 10bits], [DUB], [Dual-Audio], [FLAC]. A bracket that is
only a hash is not the group. A trailing -Group on a scene release is the
group. The last word of the release name can be the group, as in BONE. A
resolution, codec, audio, or source word such as DVDRip or WEB-DL is not the
group. none means the release has no group, and that is a complete answer.

For a movie, the main feature is the requested film, not a sample, trailer,
or a different title. CAM, TS, and telesync recordings are the wrong content.
""".strip()
