pandoc ./combined.md -t json -o ./document.json

python3 ./export/escp2.py \
    ./document.json \
    ./document.prn \
    --title "Wetboek der Idioten" \
    --subtitle "Nederlandsche Editie"