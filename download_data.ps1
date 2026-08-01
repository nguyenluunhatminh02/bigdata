$url = "https://cs.stanford.edu/people/alecmgo/trainingandtestdata/training.1600000.processed.noemoticon.csv"
$output = "data/sentiment140.csv"
Write-Host "Downloading Sentiment140 dataset from Stanford..."
Invoke-WebRequest -Uri $url -OutFile $output
Write-Host "Downloaded sentiment140.csv ($((Get-Item $output).Length / 1MB) MB)"
