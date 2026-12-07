// F1 dataset upload page: the Dropzone for Grand Prix CSV files.
//
// Each dropped file is posted to /f1_dataset/file/upload, which validates it
// and keeps it in the user's temp folder. An accepted file gets a hidden
// csv_files-N input inside #uploaded_models_form, which the upload script of
// the dataset feature sends with the rest of the form. A rejected file is
// listed with the errors the server found in it.
//
// The asset registry serves this script on every page, so it only wires
// anything when the F1 upload form is there. It runs before Dropzone looks
// for its forms (on DOMContentLoaded), which is what makes the options apply.
(function () {
    if (!document.getElementById('f1Dropzone')) {
        return;
    }

    let csvFileIndex = 0;

    function showFileErrors(title, errors) {
        const box = document.getElementById('f1_file_errors');
        const block = document.createElement('div');
        block.className = 'mb-2';

        const heading = document.createElement('p');
        heading.className = 'mb-1';
        heading.textContent = title;
        block.appendChild(heading);

        if (errors.length) {
            const list = document.createElement('ul');
            errors.forEach(function (error) {
                const item = document.createElement('li');
                item.textContent = error;
                list.appendChild(item);
            });
            block.appendChild(list);
        }

        box.appendChild(block);
        box.style.display = 'block';
    }

    function acceptedFilesCount() {
        return document.querySelectorAll('#f1_file_list input[name^="csv_files-"]').length;
    }

    Dropzone.options.f1Dropzone = {
        paramName: 'file',
        maxFilesize: 10,
        acceptedFiles: '.csv',
        dictDefaultMessage: 'Drop Grand Prix CSV files here or click to upload',
        init: function () {
            const dropzone = this;

            this.on('success', function (file, response) {
                show_upload_dataset();

                const item = document.createElement('li');
                item.className = 'mb-2';

                const name = document.createElement('h4');
                name.className = 'd-inline me-2';
                name.textContent = response.filename;
                item.appendChild(name);

                const summary = document.createElement('span');
                summary.className = 'text-muted me-2';
                summary.textContent = response.grand_prix_count + ' Grand Prix';
                item.appendChild(summary);

                const input = document.createElement('input');
                input.type = 'hidden';
                input.name = 'csv_files-' + (csvFileIndex++);
                input.value = response.filename;
                item.appendChild(input);

                const remove = document.createElement('button');
                remove.type = 'button';
                remove.className = 'btn btn-outline-danger btn-sm';
                remove.textContent = 'Delete file';
                remove.addEventListener('click', function () {
                    fetch('/f1_dataset/file/delete', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({file: response.filename})
                    }).finally(function () {
                        item.remove();
                        dropzone.removeFile(file);
                        if (acceptedFilesCount() === 0) {
                            document.getElementById('upload_dataset').style.display = 'none';
                            clean_upload_errors();
                        }
                    });
                });
                item.appendChild(remove);

                document.getElementById('f1_file_list').appendChild(item);
            });

            this.on('error', function (file, response) {
                // Dropzone itself rejects a wrong type or size with a string;
                // the server answers with {message, errors}.
                const message = typeof response === 'string' ? response : (response && response.message) || 'Error';
                const errors = (response && Array.isArray(response.errors)) ? response.errors : [];
                showFileErrors(file.name + ': ' + message, errors);
                dropzone.removeFile(file);
            });
        }
    };
})();
