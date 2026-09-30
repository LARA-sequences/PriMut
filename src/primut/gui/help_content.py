"""
HTML help content for the PriMut side panel.

Each page has a dedicated explanation, plus a general introduction and links
between modules. The content is a restricted HTML subset (headings, paragraphs,
lists, links, inline code) rendered in a ``QTextBrowser``. Cross-module links
use the ``primut://page`` URL scheme, which the
:class:`~primut.gui.widgets.HelpPanel` intercepts to navigate between pages.
"""

from __future__ import annotations

#: The URL scheme used for cross-module links in the help panel.
LINK_SCHEME = "primut"

#: A short, general introduction shown at the top of every page's help.
GENERAL_INTRO: str = """
<h2>What is PriMut?</h2>
<p><b>PriMut</b> is a <i>site-directed mutagenesis (SDM) planner</i>. You describe
a wild-type sequence and the mutations you want to introduce; PriMut then designs
the primers, works out an efficient build order, and generates a complete,
lab-ready protocol (HTML, PDF, and JSON).</p>
<p>The modules are organised as a guided workflow. The links below jump between
them.</p>
<h3>Modules</h3>
<ul>
<li><a href="primut://SelectionPage">Home</a> &mdash; pick a template or start from scratch</li>
<li><a href="primut://InputPage">User Input</a> &mdash; paste/upload the sequence, pick mutations</li>
<li><a href="primut://DatabankPage">Variant Databank</a> &mdash; browse and manage saved variants</li>
<li><a href="primut://WtProteinPage">Wildtype Protein</a> &mdash; view the wild-type protein</li>
<li><a href="primut://VariantProteinPage">Variant Proteins</a> &mdash; view the designed variants</li>
<li><a href="primut://ProtocolPage">Protocol Results</a> &mdash; the final build protocol</li>
<li><a href="primut://PrimerPage">Primer</a> &mdash; the designed primer pairs</li>
<li><a href="primut://MutationExtractorPage">Mutation Extractor</a> &mdash; pull mutations from a document</li>
<li><a href="primut://MutationFailurePage">Mutagenesis Review</a> &mdash; correct a failed workflow from sequencing</li>
<li><a href="primut://SlicePage">SLiCE Designer</a> &mdash; SLiCE cloning parameters</li>
<li><a href="primut://SettingsPage">Settings</a> &mdash; appearance, tables, output</li>
</ul>
"""

#: Per-page HTML help text, keyed by page class name.
PAGE_HELP: dict[str, str] = {
    "SelectionPage": """
<h1>Home &mdash; Template Selection</h1>
<p>This is the starting point. Choose how to begin:</p>
<ul>
<li><b>Start from scratch</b> &mdash; go to
    <a href="primut://InputPage">User Input</a> and paste or upload your own
    sequence.</li>
<li><b>Pick a saved variant</b> &mdash; open the
    <a href="primut://DatabankPage">Variant Databank</a> to load a previously
    designed variant and its mutations.</li>
<li><b>Resume a previous run</b> &mdash; the <b>Recent workflows</b> list below
    shows your last saved runs (with their PDB / UniProt source); click
    <b>Recall</b> to restore a run's inputs and re-show its protocol.</li>
</ul>
<p>Once a template is chosen, the workflow flows through
<a href="primut://InputPage">User Input</a> &rarr; primer design &rarr;
<a href="primut://ProtocolPage">Protocol Results</a>.</p>
""",
    "InputPage": """
<h1>User Input</h1>
<p>Provide the sequence you want to mutate and the target mutations.</p>
<h2>Sequence</h2>
<p>Paste a FASTA or raw sequence, click <b>Upload Sequence</b> to load a file, or
enter a <b>PDB code</b> / <b>UniProt</b> accession and press <b>Fetch</b> to
retrieve it from the database. DNA/RNA is automatically translated to protein
using the genetic-code table chosen in
<a href="primut://SettingsPage">Settings</a>.</p>
<p>A coloured <b>sequence view</b> appears once the sequence is loaded. Each
amino acid / base is a clickable box; hover for its name and position, and
<b>click a box</b> to pick a new residue from a drop-down menu &mdash; the
resulting mutation is added to the current variant.</p>
<h2>Target mutations</h2>
<p>One variant per line, comma-separated within a variant, e.g.
<code>N123G,L58A</code>. Picking mutations in the sequence view appends them to
the last (current) line; press <b>New variant</b> to start a line for another
variant. Use the
<a href="primut://MutationExtractorPage">Mutation Extractor</a> to pull these out
of a document automatically.</p>
<p>The <b>Variant prefix</b> defaults to the entered <b>PDB code</b> or
<b>UniProt</b> ID (PDB preferred); edit it to override. When you <b>fetch or
paste a new sequence</b>, the variants for the previous sequence are stored in
the
<a href="primut://DatabankPage">Variant Databank</a> &mdash; labelled to include
that sequence, e.g. <code>4HHB-01</code> &mdash; and all inputs are cleared for
the new sequence.</p>
<h2>Run</h2>
<p><b>Run Complete Workflow</b> designs the primers (see
<a href="primut://PrimerPage">Primer</a>) and generates the protocol (see
<a href="primut://ProtocolPage">Protocol Results</a>). When it finishes, the
rendered protocol is <b>shown directly in the main window</b> and the files are
written to the output directory.</p>
<h2>Saved workflows</h2>
<p>Every run is <b>persisted to the local SQLite database</b>, including the
sequence and its <b>PDB / UniProt</b> identifiers, the target mutations, the
parameters, and the generated protocol. Use the <b>Saved workflows</b> list to
<b>Recall</b> a previous run (restoring its inputs and re-showing its protocol)
or to <b>Delete</b> one you no longer need.</p>
""",
    "DatabankPage": """
<h1>Variant Databank</h1>
<p>A local, SQLModel-backed store of your designed variants. Each entry keeps the
variant label and its set of mutations.</p>
<ul>
<li><b>Add</b> a new variant (label + mutations).</li>
<li><b>Select</b> a variant to load it back into
    <a href="primut://InputPage">User Input</a> for re-design or export.</li>
<li><b>Delete</b> variants you no longer need.</li>
</ul>
<p>Use <a href="primut://MutationFailurePage">Mutagenesis Review</a> to correct a
previously-planned workflow after sequencing reveals a missing mutation, re-using
what is already available.</p>
""",
    "WtProteinPage": """
<h1>Wildtype Protein</h1>
<p>Shows the wild-type protein translated from the DNA template in
<a href="primut://InputPage">User Input</a>. This is the reference sequence your
mutations are defined against (positions are 1-based, protein coordinates).</p>
<p>Compare it with the <a href="primut://VariantProteinPage">Variant Proteins</a>
page to see the effect of your mutations.</p>
""",
    "VariantProteinPage": """
<h1>Variant Proteins</h1>
<p>Displays the designed variant proteins, with the mutations applied relative to
the <a href="primut://WtProteinPage">Wildtype Protein</a>. Each variant is listed
with its mutations and the resulting sequence.</p>
<p>Once you are happy, run the workflow from
<a href="primut://InputPage">User Input</a> to generate primers and the
protocol.</p>
""",
    "ProtocolPage": """
<h1>Protocol Results</h1>
<p>The final, lab-ready build protocol, generated by the workflow. It includes
the build order, per-step reactions, and primer usage.</p>
<p>After a run, the <b>self-contained HTML protocol is displayed right here in
the window</b> (use the <b>HTML view</b> / <b>Text view</b> toggle to switch
between the rendered document and a plain-text summary). A recalled
<a href="primut://InputPage">saved workflow</a> re-displays its stored protocol
here without re-running.</p>
<p><b>Open HTML in browser</b> opens the exported file in your default browser,
where it can be printed to PDF. The primer pairs are shown on the
<a href="primut://PrimerPage">Primer</a> page, and variants can be inspected in
the <a href="primut://DatabankPage">Variant Databank</a>.</p>
""",
    "PrimerPage": """
<h1>Primer</h1>
<p>The primer pairs designed for each mutation (or mutation group). For every set
you see the forward/reverse primers, their melting temperatures (Tm), lengths,
GC content, and the overlap that introduces the mutation.</p>
<p>Primers are designed in the
<a href="primut://InputPage">User Input</a> workflow and summarised in the
<a href="primut://ProtocolPage">Protocol Results</a>.</p>
""",
    "MutationExtractorPage": """
<h1>Mutation Extractor</h1>
<p>Paste a document (paper text, a methods section, a table) and PriMut extracts
the mutation names it finds, e.g. <code>N123G</code>, <code>L58A</code>. The
extracted list can be copied into the
<a href="primut://InputPage">User Input</a> mutations box.</p>
<p>This is handy when transcribing a variant from a published description.</p>
""",
    "MutationFailurePage": """
<h1>Mutagenesis Review</h1>
<p>After sequencing a constructed variant, if one or more target mutations were
not inserted, use this page to correct the previously-planned workflow.</p>
<p>Select the variant, record the mutations that sequencing actually <b>obtained</b>,
and generate a corrected strategy that re-adjusts the original plan and re-uses
what is already available (existing databank constructs are treated as templates).</p>
<p>The corrected constructs are stored back in the
<a href="primut://DatabankPage">Variant Databank</a> with their <b>parent
dependency</b> recorded, so the mutagenesis tree is traceable.</p>
""",
    "SlicePage": """
<h1>SLiCE Designer</h1>
<p>Configure <b>SLiCE</b> (Scarf-Like In vitro Cloning by Extension) parameters:
the melting-temperature range for the annealing step and the plasmid/insert
details. SLiCE is an isothermal, recombineering-based cloning method that
PriMut's build order can target.</p>
<p>The parameters feed the build-order planner used by the workflow in
<a href="primut://InputPage">User Input</a> and shown in
<a href="primut://ProtocolPage">Protocol Results</a>.</p>
""",
    "SettingsPage": """
<h1>Settings</h1>
<p>Configure appearance and workflow behaviour:</p>
<ul>
<li><b>Colour scheme</b> &mdash; the GUI palette, including several
    colourblind-safe options.</li>
<li><b>DNA &rarr; protein translation table</b> &mdash; the genetic-code table
    used when a DNA/RNA sequence is auto-converted to protein.</li>
<li><b>Sequence residue colours</b> &mdash; the per-amino-acid / per-base colour
    scheme for the sequence view, with colourblind-safe options.</li>
<li><b>Output directory</b> &mdash; where exported protocols are written.</li>
</ul>
<p>Settings are persisted automatically. See the
<a href="primut://SelectionPage">Home</a> page for the overall workflow.</p>
""",
}

#: A fallback message for pages without dedicated help text.
_FALLBACK: str = """
<h1>Help</h1>
<p>No dedicated help text is available for this page yet.</p>
{intro}
"""

#: Short display titles for each module (used in the help panel header).
PAGE_HELP_TITLE: dict[str, str] = {
    "SelectionPage": "Home",
    "InputPage": "User Input",
    "DatabankPage": "Variant Databank",
    "WtProteinPage": "Wildtype Protein",
    "VariantProteinPage": "Variant Proteins",
    "ProtocolPage": "Protocol Results",
    "PrimerPage": "Primer",
    "MutationExtractorPage": "Mutation Extractor",
    "MutationFailurePage": "Mutagenesis Review",
    "SlicePage": "SLiCE Designer",
    "SettingsPage": "Settings",
}


def help_for_page(page_class_name: str) -> str:
    """
    Return the HTML help for a page, prefixed with the general introduction.

    :param page_class_name: the page class name (e.g. ``"InputPage"``).
    :return: an HTML string (general intro + the page's help).
    """
    body = PAGE_HELP.get(page_class_name)
    if body is None:
        body = _FALLBACK.format(intro=GENERAL_INTRO)
    return GENERAL_INTRO + body
