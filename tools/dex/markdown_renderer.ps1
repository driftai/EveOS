$ErrorActionPreference = 'Stop'
$utf8 = [System.Text.UTF8Encoding]::new($false, $true)
[Console]::InputEncoding = $utf8
[Console]::OutputEncoding = $utf8
$null = ConvertFrom-Markdown -InputObject '# Initialize Markdown pipeline'
$builder = [Markdig.MarkdownPipelineBuilder]::new()
$null = [Markdig.MarkdownExtensions]::UseAutoIdentifiers(
    $builder, [Markdig.Extensions.AutoIdentifiers.AutoIdentifierOptions]::GitHub)
$pipeline = $builder.Build()
$inputs = [Console]::In.ReadToEnd() | ConvertFrom-Json -AsHashtable
$rendered = [ordered]@{}
foreach ($path in $inputs.Keys) {
    $rendered[$path] = [Markdig.Markdown]::ToHtml($inputs[$path], $pipeline)
}
$assembly = [Markdig.Markdown].Assembly
[ordered]@{
    engine = 'Markdig'
    profile = 'GitHub'
    version = $assembly.GetName().Version.ToString()
    binarySha256 = (Get-FileHash -LiteralPath $assembly.Location -Algorithm SHA256).Hash.ToLowerInvariant()
    html = $rendered
} | ConvertTo-Json -Depth 5 -Compress
