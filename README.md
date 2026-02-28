cd ~/OneDrive/Desktop/hluebbering.github.io/cocktail-viz
git remote remove origin
git remote add origin https://github.com/hluebbering/cocktail-viz.git
git push -u origin main


git add requirements.txt .streamlit/config.toml
git commit -m "Add Streamlit deploy config"
git push