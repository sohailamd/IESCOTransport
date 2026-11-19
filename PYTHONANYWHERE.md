# Host IESCO Transport on PythonAnywhere

This upload contains source code only. The online test starts with an empty fleet and uses its own database, uploads, and keys. Add sample vehicles and photos after signing in.

1. Create a Beginner account at [PythonAnywhere](https://www.pythonanywhere.com/). Under **Web**, choose **Add a new web app → Manual configuration**. Choose Python 3.13 if available, or 3.12. Note the full hostname displayed on the Web tab.
2. Upload `iesco-transport-pythonanywhere.zip` to your home folder using **Files**. Open a **Bash** console and run the following, replacing the example hostname with yours. If the Web tab uses Python 3.12, change `python3.13` to `python3.12`.

   ```bash
   cd ~
   unzip iesco-transport-pythonanywhere.zip -d iesco-transport
   cd ~/iesco-transport
   mkvirtualenv --python=python3.13 iesco-test
   python -m pip install --no-cache-dir -r requirements.txt
   python scripts/pythonanywhere.py yourusername.pythonanywhere.com
   ```

   When prompted, set a test administrator username and password. Keep your password private.

3. In **Web → Virtualenv**, enter `iesco-test`. In **Web → Code**, open the WSGI configuration file and replace its contents with the following. Replace `YOURUSERNAME` with your PythonAnywhere username.

   ```python
   import sys
   sys.path.insert(0, "/home/YOURUSERNAME/iesco-transport")
   from scripts.pythonanywhere import configure
   configure()
   from tms.wsgi import application
   ```

4. Enable **Force HTTPS** in the Web tab if available. Click **Reload** and visit the HTTPS address shown there. The initial administrator signs in with the password you chose and enrolls an authenticator.

Keep the private `~/.iesco-transport-test` directory out of public file mappings and source uploads. It stores the online test database, attachments, and keys. Keep the Windows project's `data/` directory, runtime keys, backups, and existing credentials on your PC.

[PythonAnywhere's guide for existing Django projects](https://help.pythonanywhere.com/pages/DeployExistingDjangoProject/)
