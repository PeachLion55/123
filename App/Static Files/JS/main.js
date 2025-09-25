// app/static/js/main.js

document.addEventListener('DOMContentLoaded', function() {
    // Function to render Plotly charts from JSON data in data-chart-json attribute
    window.renderPlotlyCharts = function() {
        document.querySelectorAll('.plotly-chart-container[data-chart-json]').forEach(function(container) {
            const chartJson = container.getAttribute('data-chart-json');
            if (chartJson) {
                try {
                    // Plotly Python can return a JSON stringified dict of figure, or just the dict
                    // So we try parsing twice to be safe against double stringification
                    let parsedChart = JSON.parse(chartJson);
                    let finalChartData = typeof parsedChart === 'string' ? JSON.parse(parsedChart) : parsedChart;
                    
                    // Clear existing content to prevent multiple charts on re-render (e.g., tab switch)
                    container.innerHTML = ''; 

                    Plotly.newPlot(container, finalChartData.data, finalChartData.layout, {responsive: true});
                    console.log(`Plotly chart rendered in #${container.id}`);
                } catch (e) {
                    console.error('Error parsing or rendering Plotly chart JSON for container:', container.id, e, chartJson);
                    container.innerHTML = `<div class="alert alert-danger mt-3 w-100 text-center">Error loading chart for ${container.id}.</div>`;
                }
            } else {
                // If chartJson is explicitly empty or null (e.g. from backend with no data), do nothing,
                // the template likely shows a specific "No data" message.
            }
        });
    }

    // Call render charts on initial load
    renderPlotlyCharts();

    // Re-render charts for content inside Bootstrap tabs when tabs are shown
    const tabTriggers = document.querySelectorAll('button[data-bs-toggle="tab"]');
    tabTriggers.forEach(tabTrigger => {
        tabTrigger.addEventListener('shown.bs.tab', event => {
            console.log(`Tab '${event.target.id}' was shown. Re-rendering charts.`);
            renderPlotlyCharts();
        });
    });

    // Update market session timer dynamically
    const marketTimerElement = document.getElementById('market-timer');
    if (marketTimerElement) {
        let timerText = marketTimerElement.innerText;
        // Check if timer is still counting down or already shows "Closing..."
        if (timerText.includes(":")) {
            let parts = timerText.split(':').map(Number);
            let totalSeconds = parts[0] * 3600 + parts[1] * 60 + parts[2];

            const timerInterval = setInterval(function() {
                if (totalSeconds <= 0) {
                    marketTimerElement.innerText = "Closing...";
                    clearInterval(timerInterval);
                    return;
                }
                totalSeconds--;
                let hours = Math.floor(totalSeconds / 3600);
                let minutes = Math.floor((totalSeconds % 3600) / 60);
                let seconds = totalSeconds % 60;

                marketTimerElement.innerText = 
                    `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
            }, 1000);
        }
    }


    // Make multi-select dropdowns stay open on checkbox clicks
    document.querySelectorAll('.multi-select-dropdown .dropdown-menu').forEach(menu => {
        menu.addEventListener('click', function(e) {
            // Prevent event from bubbling up and closing the dropdown when clicking inside the menu, especially on a checkbox.
            e.stopPropagation();

            // Optional: If you want to automatically toggle checkbox state when clicking anywhere on a dropdown-item
            const dropdownItem = e.target.closest('.dropdown-item.checkbox-item');
            if (dropdownItem && !e.target.closest('input[type="checkbox"]')) {
                const checkbox = dropdownItem.querySelector('input[type="checkbox"]');
                if (checkbox) {
                    checkbox.checked = !checkbox.checked;
                    // Trigger a custom event or directly simulate form submission if filters need immediate effect
                    // Example: updateFilterSubmitButton();
                }
            }
        });
    });
    // This allows clicking on the toggle and selecting without immediate close
    document.querySelectorAll('.multi-select-dropdown .dropdown-toggle').forEach(toggle => {
        toggle.addEventListener('click', function(e) {
            e.stopPropagation();
            this.parentNode.querySelector('.dropdown-menu').classList.toggle('show'); // Manually toggle 'show' class
        });
        document.addEventListener('click', (e) => { // Close when clicking outside
            if (!toggle.contains(e.target) && !toggle.parentNode.querySelector('.dropdown-menu').contains(e.target)) {
                toggle.parentNode.querySelector('.dropdown-menu').classList.remove('show');
            }
        });
    });

    // Sidebar toggler for smaller screens (handled by Bootstrap directly but can be enhanced)
    const sidebarOffcanvas = document.getElementById('sidebarOffcanvas');
    if (sidebarOffcanvas) {
        sidebarOffcanvas.addEventListener('show.bs.offcanvas', function () {
            // Potentially add logic for when sidebar opens
        });
        sidebarOffcanvas.addEventListener('hide.bs.offcanvas', function () {
            // Potentially add logic for when sidebar closes
        });
    }

    // Smooth scroll for internal links if desired (not critical for dashboard, but useful)
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', function (e) {
            e.preventDefault();
            document.querySelector(this.getAttribute('href')).scrollIntoView({
                behavior: 'smooth'
            });
        });
    });
});