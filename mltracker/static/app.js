const { createApp, nextTick } = Vue;

createApp({
    data() {
        return {
            series: [],
            measurements: [],
            selectedSeries: [],
            filters: { from: '', to: '' },
            selectedMeasurementId: null,
            loading: false,
            adminLoading: false,
            error: '',
            message: '',
            token: sessionStorage.getItem('adminToken') || '',
            adminVisible: false,
            sensors: [],
            newApiKey: '',
            editingSeriesId: null,
            chartInstance: null,
            loginForm: { username: sessionStorage.getItem('adminUsername') || 'admin', password: '' },
            seriesForm: { name: '', minValue: 0, maxValue: 100, color: '#356ae6', icon: 'circle', unit: '%' },
            sensorForm: { name: '', seriesId: '' },
            passwordForm: { currentPassword: '', newPassword: '' },
        };
    },
    computed: {
        selectedSeriesObjects() {
            const ids = new Set(this.selectedSeries.map(Number));
            return this.series.filter(item => ids.has(Number(item.id)));
        },
        latestMeasurement() {
            return this.measurements.reduce((latest, item) => {
                if (!latest || Date.parse(item.timestamp) > Date.parse(latest.timestamp)) return item;
                return latest;
            }, null);
        },
        tableRows() {
            const rows = new Map();
            for (const item of this.measurements) {
                if (!rows.has(item.timestamp)) rows.set(item.timestamp, { timestamp: item.timestamp, values: {} });
                rows.get(item.timestamp).values[item.seriesId] = item;
            }
            return [...rows.values()].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
        },
    },
    async mounted() {
        await this.loadSeries();
    },
    methods: {
        async request(path, { method = 'GET', body, auth = false } = {}) {
            const headers = { Accept: 'application/json' };
            if (body !== undefined) headers['Content-Type'] = 'application/json';
            if (auth && this.token) headers.Authorization = `Bearer ${this.token}`;
            let response;
            try {
                response = await fetch(path, {
                    method,
                    headers,
                    body: body === undefined ? undefined : JSON.stringify(body),
                });
            } catch (error) {
                throw new Error('Nie udało się połączyć z serwerem.');
            }
            const text = await response.text();
            let data = null;
            if (text) {
                try {
                    data = JSON.parse(text);
                } catch (error) {
                    data = null;
                }
            }
            if (!response.ok) {
                const fieldErrors = data?.errors?.map(item => `${item.field}: ${item.message}`).join(', ');
                throw new Error(fieldErrors || data?.detail || data?.title || `Błąd HTTP ${response.status}`);
            }
            return data;
        },
        showError(error) {
            this.error = error.message || String(error);
            this.message = '';
        },
        showMessage(message) {
            this.message = message;
            this.error = '';
            window.setTimeout(() => {
                if (this.message === message) this.message = '';
            }, 4000);
        },
        async loadSeries() {
            this.loading = true;
            this.error = '';
            try {
                const previous = new Set(this.selectedSeries.map(Number));
                this.series = await this.request('/api/series');
                this.selectedSeries = previous.size
                    ? this.series.filter(item => previous.has(Number(item.id))).map(item => item.id)
                    : this.series.map(item => item.id);
                await this.loadMeasurements();
            } catch (error) {
                this.showError(error);
            } finally {
                this.loading = false;
            }
        },
        async loadMeasurements() {
            if (!this.selectedSeries.length) {
                this.measurements = [];
                await nextTick();
                this.renderChart();
                return;
            }
            this.loading = true;
            this.error = '';
            const params = new URLSearchParams({
                series: this.selectedSeries.join(','),
                limit: '10000',
            });
            if (this.filters.from) params.set('from', new Date(this.filters.from).toISOString());
            if (this.filters.to) params.set('to', new Date(this.filters.to).toISOString());
            try {
                this.measurements = await this.request(`/api/measurements?${params}`);
                if (!this.measurements.some(item => item.id === this.selectedMeasurementId)) {
                    this.selectedMeasurementId = null;
                }
                await nextTick();
                this.renderChart();
            } catch (error) {
                this.showError(error);
            } finally {
                this.loading = false;
            }
        },
        resetFilters() {
            this.filters = { from: '', to: '' };
            this.selectedSeries = this.series.map(item => item.id);
            this.loadMeasurements();
        },
        renderChart() {
            if (this.chartInstance) {
                this.chartInstance.destroy();
                this.chartInstance = null;
            }
            if (!this.$refs.chart || !this.measurements.length) return;
            const datasets = this.selectedSeriesObjects.map(item => ({
                label: item.name,
                data: this.measurements
                    .filter(measurement => Number(measurement.seriesId) === Number(item.id))
                    .map(measurement => ({
                        x: Date.parse(measurement.timestamp),
                        y: measurement.value,
                        measurementId: measurement.id,
                    })),
                borderColor: item.color,
                backgroundColor: item.color,
                pointStyle: item.icon || 'circle',
                pointRadius: context => context.raw.measurementId === this.selectedMeasurementId ? 8 : 4,
                pointHoverRadius: 7,
                borderWidth: 2,
                tension: 0.25,
                showLine: true,
            }));
            this.chartInstance = new Chart(this.$refs.chart, {
                type: 'scatter',
                data: { datasets },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    parsing: false,
                    interaction: { mode: 'nearest', intersect: false },
                    onClick: (_, elements, chart) => {
                        if (!elements.length) return;
                        const element = elements[0];
                        const point = chart.data.datasets[element.datasetIndex].data[element.index];
                        const measurement = this.measurements.find(item => item.id === point.measurementId);
                        if (measurement) this.selectMeasurement(measurement);
                    },
                    plugins: {
                        legend: {
                            position: 'bottom',
                            labels: { usePointStyle: true, boxWidth: 10, padding: 20 },
                        },
                        tooltip: {
                            callbacks: {
                                title: items => this.formatDate(new Date(items[0].parsed.x).toISOString()),
                            },
                        },
                    },
                    scales: {
                        x: {
                            type: 'linear',
                            ticks: {
                                callback: value => new Intl.DateTimeFormat('pl-PL', {
                                    day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
                                }).format(new Date(value)),
                                maxRotation: 0,
                            },
                            grid: { color: '#e8ebef' },
                        },
                        y: {
                            title: { display: true, text: 'Wartość' },
                            grid: { color: '#e8ebef' },
                        },
                    },
                },
            });
        },
        selectMeasurement(measurement) {
            this.selectedMeasurementId = measurement.id;
            this.renderChart();
        },
        formatDate(value) {
            return new Intl.DateTimeFormat('pl-PL', {
                dateStyle: 'short', timeStyle: 'medium',
            }).format(new Date(value));
        },
        formatValue(value) {
            return new Intl.NumberFormat('pl-PL', { maximumFractionDigits: 4 }).format(value);
        },
        symbolClass(icon) {
            return `symbol-${icon || 'circle'}`;
        },
        seriesName(id) {
            return this.series.find(item => Number(item.id) === Number(id))?.name || `Seria ${id}`;
        },
        printView() {
            window.print();
        },
        async openAdmin() {
            this.adminVisible = true;
            this.error = '';
            if (this.token) await this.loadSensors();
        },
        closeAdmin() {
            this.adminVisible = false;
            this.newApiKey = '';
        },
        async login() {
            this.adminLoading = true;
            try {
                const result = await this.request('/api/auth/login', { method: 'POST', body: this.loginForm });
                this.token = result.accessToken;
                sessionStorage.setItem('adminToken', this.token);
                sessionStorage.setItem('adminUsername', this.loginForm.username);
                this.loginForm.password = '';
                await this.loadSensors();
            } catch (error) {
                this.showError(error);
            } finally {
                this.adminLoading = false;
            }
        },
        async logout() {
            try {
                await this.request('/api/auth/logout', { method: 'POST', auth: true });
            } catch (error) {
                this.showError(error);
            }
            this.token = '';
            this.sensors = [];
            sessionStorage.removeItem('adminToken');
            this.closeAdmin();
        },
        resetSeriesForm() {
            this.editingSeriesId = null;
            this.seriesForm = { name: '', minValue: 0, maxValue: 100, color: '#356ae6', icon: 'circle', unit: '%' };
        },
        editSeries(item) {
            this.editingSeriesId = item.id;
            this.seriesForm = {
                name: item.name,
                minValue: item.minValue,
                maxValue: item.maxValue,
                color: item.color,
                icon: item.icon || 'circle',
                unit: item.unit || '',
            };
        },
        async saveSeries() {
            if (Number(this.seriesForm.minValue) >= Number(this.seriesForm.maxValue)) {
                this.showError(new Error('Minimum musi być mniejsze od maksimum.'));
                return;
            }
            const path = this.editingSeriesId ? `/api/series/${this.editingSeriesId}` : '/api/series';
            const method = this.editingSeriesId ? 'PUT' : 'POST';
            try {
                await this.request(path, { method, body: this.seriesForm, auth: true });
                this.showMessage(this.editingSeriesId ? 'Zapisano zmiany serii.' : 'Dodano serię.');
                this.resetSeriesForm();
                await this.loadSeries();
            } catch (error) {
                this.showError(error);
            }
        },
        async removeSeries(item) {
            if (!window.confirm(`Usunąć serię „${item.name}” wraz z jej wynikami i sensorami?`)) return;
            try {
                await this.request(`/api/series/${item.id}`, { method: 'DELETE', auth: true });
                this.showMessage('Usunięto serię.');
                await this.loadSeries();
                await this.loadSensors();
            } catch (error) {
                this.showError(error);
            }
        },
        async loadSensors() {
            try {
                this.sensors = await this.request('/api/sensors', { auth: true });
            } catch (error) {
                if (error.message.toLowerCase().includes('token')) {
                    this.token = '';
                    sessionStorage.removeItem('adminToken');
                }
                this.showError(error);
            }
        },
        async registerSensor() {
            try {
                const sensor = await this.request('/api/sensors', {
                    method: 'POST', body: this.sensorForm, auth: true,
                });
                this.newApiKey = sensor.apiKey;
                this.sensorForm = { name: '', seriesId: '' };
                this.showMessage('Sensor został zarejestrowany.');
                await this.loadSensors();
            } catch (error) {
                this.showError(error);
            }
        },
        async copyApiKey() {
            try {
                await navigator.clipboard.writeText(this.newApiKey);
                this.showMessage('Klucz skopiowany do schowka.');
            } catch (error) {
                this.showError(new Error('Nie udało się skopiować klucza.'));
            }
        },
        async removeSensor(sensor) {
            if (!window.confirm(`Wyrejestrować sensor „${sensor.name}”?`)) return;
            try {
                await this.request(`/api/sensors/${sensor.id}`, { method: 'DELETE', auth: true });
                this.showMessage('Sensor został wyrejestrowany.');
                await this.loadSensors();
            } catch (error) {
                this.showError(error);
            }
        },
        async changePassword() {
            try {
                await this.request('/api/auth/password', {
                    method: 'PUT', body: this.passwordForm, auth: true,
                });
                this.passwordForm = { currentPassword: '', newPassword: '' };
                this.showMessage('Hasło zostało zmienione.');
            } catch (error) {
                this.showError(error);
            }
        },
    },
}).mount('#app');
