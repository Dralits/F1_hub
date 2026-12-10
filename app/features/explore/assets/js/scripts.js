// The whole file is inert outside /explore: the asset registry serves it on
// every page, so each entry point checks for the search form first.
function on_explore_page() {
    return document.getElementById('filters') !== null;
}

document.addEventListener('DOMContentLoaded', () => {
    if (!on_explore_page()) return;
    send_query();
});

function send_query() {

    console.log("send query...")

    document.getElementById('results').innerHTML = '';
    document.getElementById("results_not_found").style.display = "none";
    console.log("hide not found icon");

    const filters = document.querySelectorAll('#filters input, #filters select, #filters [type="radio"]');

    // Sequencing guard: each new query supersedes the previous one, so the
    // in-flight request is aborted before a new one starts. Only the latest
    // response can repaint the result list.
    let inFlightController = null;

    filters.forEach(filter => {
        // Selects and radios do not fire "input" on every browser (Chrome only
        // fires "change" for a programmatic option click), so both events run
        // the search. When a control fires both, the abort guard collapses
        // them into a single repaint.
        ['input', 'change'].forEach(eventType => filter.addEventListener(eventType, () => {
            show_dataset_type_filters();
            const searchCriteria = collect_search_criteria();

            if (inFlightController !== null) {
                inFlightController.abort();
            }
            inFlightController = new AbortController();

            fetch('/explore', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(searchCriteria),
                signal: inFlightController.signal,
            })
                .then(response => response.json())
                .then(data => {

                    console.log(data);
                    document.getElementById('results').innerHTML = '';
                    render_facets(data.facets);

                    // results counter
                    const resultCount = data.datasets.length;
                    const resultText = resultCount === 1 ? 'dataset' : 'datasets';
                    document.getElementById('results_number').textContent = `${resultCount} ${resultText} found`;

                    if (resultCount === 0) {
                        console.log("show not found icon");
                        document.getElementById("results_not_found").style.display = "block";
                    } else {
                        document.getElementById("results_not_found").style.display = "none";
                    }


                    data.datasets.forEach(dataset => {
                        // With Elasticsearch, what matched the query comes with its words in <mark>.
                        const highlight = dataset.highlight || {matches: []};
                        let card = document.createElement('div');
                        card.className = 'col-12';
                        card.innerHTML = `
                            <div class="card">
                                <div class="card-body">
                                    <div class="d-flex align-items-center justify-content-between">
                                        <h3><a href="${dataset.url}">${highlight.title || dataset.title}</a></h3>
                                        <div>
                                            <span class="badge bg-dark">${dataset.dataset_type_label}</span>
                                            <span class="badge bg-primary" style="cursor: pointer;" onclick="set_publication_type_as_query('${dataset.publication_type}')">${dataset.publication_type}</span>
                                        </div>
                                    </div>
                                    <p class="text-secondary">${formatDate(dataset.created_at)}</p>

                                    <div class="row mb-2">

                                        <div class="col-md-4 col-12">
                                            <span class=" text-secondary">
                                                Description
                                            </span>
                                        </div>
                                        <div class="col-md-8 col-12">
                                            <p class="card-text">${highlight.description || dataset.description}</p>
                                        </div>

                                    </div>

                                    <div class="row mb-2">

                                        <div class="col-md-4 col-12">
                                            <span class=" text-secondary">
                                                Authors
                                            </span>
                                        </div>
                                        <div class="col-md-8 col-12">
                                            ${dataset.authors.map(author => `
                                                <p class="p-0 m-0">${author.name}${author.affiliation ? ` (${author.affiliation})` : ''}${author.orcid ? ` (${author.orcid})` : ''}</p>
                                            `).join('')}
                                        </div>

                                    </div>

                                    <div class="row mb-2">

                                        <div class="col-md-4 col-12">
                                            <span class=" text-secondary">
                                                Tags
                                            </span>
                                        </div>
                                        <div class="col-md-8 col-12">
                                            ${dataset.tags.map(tag => `<span class="badge bg-primary me-1" style="cursor: pointer;" onclick="set_tag_as_query('${tag}')">${tag}</span>`).join('')}
                                        </div>

                                    </div>

                                    ${highlight.matches.map(match => `
                                        <div class="row mb-2">
                                            <div class="col-md-4 col-12">
                                                <span class=" text-secondary">${match.label}</span>
                                            </div>
                                            <div class="col-md-8 col-12">
                                                <p class="card-text">${match.fragments.join(' \u2026 ')}</p>
                                            </div>
                                        </div>
                                    `).join('')}

                                    <div class="row">

                                        <div class="col-md-4 col-12">

                                        </div>
                                        <div class="col-md-8 col-12">
                                            <a href="${dataset.url}" class="btn btn-outline-primary btn-sm" id="search" style="border-radius: 5px;">
                                                View dataset
                                            </a>
                                            <a href="/dataset/download/${dataset.id}" class="btn btn-outline-primary btn-sm" id="search" style="border-radius: 5px;">
                                                Download (${dataset.total_size_in_human_format})
                                            </a>
                                            <button type="button" class="btn btn-outline-primary btn-sm add-to-cart" style="border-radius: 5px;" onclick="add_dataset_to_cart(${dataset.id}, this)">
                                                Add to cart
                                            </button>
                                            <span class="text-secondary ms-2 cart-message"></span>
                                        </div>


                                    </div>

                                </div>
                            </div>
                        `;

                        document.getElementById('results').appendChild(card);
                    });
                })
                .catch(error => {
                    // Aborted requests are superseded queries, not failures.
                    if (error.name !== 'AbortError') {
                        throw error;
                    }
                });
        }));
    });
}

// Every named control of the filters is sent, except the filters of a dataset
// type that is not the selected one. Without CSRF protection (TestingConfig)
// there is no csrf_token input, and the search still runs.
function collect_search_criteria() {
    const selectedType = document.querySelector('#dataset_type').value;
    const criteria = {};
    document.querySelectorAll('#filters [name]').forEach(element => {
        const typeFilters = element.closest('[data-dataset-type]');
        if (typeFilters && typeFilters.dataset.datasetType !== selectedType) return;
        if (element.type === 'radio') {
            if (element.checked) criteria[element.name] = element.value;
        } else if (element.type === 'checkbox') {
            if (element.checked) criteria[element.name] = true;
        } else {
            criteria[element.name] = element.value;
        }
    });
    Object.entries(selectedFacets).forEach(([name, value]) => criteria[name] = [value]);
    return criteria;
}

// Facets of the Elasticsearch search: the results counted by tag, author,
// publication type and year. Clicking a value narrows the results to it, and
// clicking it again undoes that. The publication type is the select's value.
const selectedFacets = {};
const FACET_TITLES = {tags: 'Tags', authors: 'Authors', publication_type: 'Publication type', years: 'Year'};

function render_facets(facets) {
    const container = document.getElementById('facets');
    container.innerHTML = '';
    Object.entries(facets).forEach(([name, buckets]) => {
        if (buckets.length === 0) return;
        const select = name === 'publication_type' ? document.getElementById('publication_type') : null;
        const group = document.createElement('div');
        group.className = 'mb-2';
        group.innerHTML = `<span class="text-secondary me-2">${FACET_TITLES[name]}</span>`;
        buckets.forEach(bucket => {
            const value = String(bucket.value);
            const selected = select ? select.value === value : String(selectedFacets[name]) === value;
            const option = select && Array.from(select.options).find(option => option.value === value);
            const badge = document.createElement('span');
            badge.className = selected ? 'badge bg-primary me-1' : 'badge bg-light text-dark border me-1';
            badge.style.cursor = 'pointer';
            badge.textContent = `${option ? option.text : value} (${bucket.count})`;
            badge.addEventListener('click', () => {
                if (select) {
                    select.value = selected ? 'any' : value;
                } else if (selected) {
                    delete selectedFacets[name];
                } else {
                    selectedFacets[name] = bucket.value;
                }
                document.getElementById('query').dispatchEvent(new Event('input', {bubbles: true}));
            });
            group.appendChild(badge);
        });
        container.appendChild(group);
    });
}

function show_dataset_type_filters() {
    const selectedType = document.querySelector('#dataset_type').value;
    document.querySelectorAll('#filters [data-dataset-type]').forEach(typeFilters => {
        typeFilters.style.display = typeFilters.dataset.datasetType === selectedType ? '' : 'none';
    });
}

function formatDate(dateString) {
    const options = {day: 'numeric', month: 'long', year: 'numeric', hour: 'numeric', minute: 'numeric'};
    const date = new Date(dateString);
    return date.toLocaleString('en-US', options);
}

// Adds every file of a result to the cart, and updates the cart count of the
// sidebar with the one the server answers.
function add_dataset_to_cart(datasetId, button) {
    const message = button.parentElement.querySelector('.cart-message');
    fetch('/dataset/cart/add', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({dataset_id: datasetId}),
    })
        .then(response => response.json())
        .then(data => {
            message.textContent = data.message;
            const count = document.getElementById('cart_count');
            if (count !== null && data.count !== undefined) {
                count.textContent = data.count;
            }
        })
        .catch(() => {
            message.textContent = 'The dataset could not be added to your cart.';
        });
}

function set_tag_as_query(tagName) {
    const queryInput = document.getElementById('query');
    queryInput.value = tagName.trim();
    queryInput.dispatchEvent(new Event('input', {bubbles: true}));
}

function set_publication_type_as_query(publicationType) {
    const publicationTypeSelect = document.getElementById('publication_type');
    for (let i = 0; i < publicationTypeSelect.options.length; i++) {
        if (publicationTypeSelect.options[i].text === publicationType.trim()) {
            // Set the value of the select to the value of the matching option
            publicationTypeSelect.value = publicationTypeSelect.options[i].value;
            break;
        }
    }
    publicationTypeSelect.dispatchEvent(new Event('input', {bubbles: true}));
}

// Guarded: the asset registry serves every feature's script on every page, so
// this file also loads where the explore form does not exist.
if (document.getElementById('clear-filters')) {
    document.getElementById('clear-filters').addEventListener('click', clearFilters);
}

function clearFilters() {

    // Reset the search query
    let queryInput = document.querySelector('#query');
    queryInput.value = "";
    // queryInput.dispatchEvent(new Event('input', {bubbles: true}));

    // Reset the publication type to its default value
    let publicationTypeSelect = document.querySelector('#publication_type');
    publicationTypeSelect.value = "any"; // replace "any" with whatever your default value is
    // publicationTypeSelect.dispatchEvent(new Event('input', {bubbles: true}));

    // Reset the sorting option
    let sortingOptions = document.querySelectorAll('[name="sorting"]');
    sortingOptions.forEach(option => {
        option.checked = option.value == "relevance"; // replace "default" with whatever your default value is
        // option.dispatchEvent(new Event('input', {bubbles: true}));
    });

    // Reset the dataset type and the filters of each type
    document.querySelector('#dataset_type').value = "any";
    document.querySelectorAll('#filters [data-dataset-type] [name]').forEach(element => {
        if (element.type === 'checkbox') {
            element.checked = false;
        } else {
            element.value = "any";
        }
    });
    Object.keys(selectedFacets).forEach(name => delete selectedFacets[name]);

    // Perform a new search with the reset filters
    queryInput.dispatchEvent(new Event('input', {bubbles: true}));
}

document.addEventListener('DOMContentLoaded', () => {

    if (!on_explore_page()) return;

    let urlParams = new URLSearchParams(window.location.search);
    let queryParam = urlParams.get('query');

    if (queryParam && queryParam.trim() !== '') {

        const queryInput = document.getElementById('query');
        queryInput.value = queryParam
        queryInput.dispatchEvent(new Event('input', {bubbles: true}));
        console.log("throw event");

    } else {
        const queryInput = document.getElementById('query');
        queryInput.dispatchEvent(new Event('input', {bubbles: true}));
    }
});