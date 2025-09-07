document.addEventListener('DOMContentLoaded', () => {
    // Booking form validation
    const bookingForm = document.querySelector('form[action*="/book_vehicle/"]');
    const startDateInput = document.getElementById('start_date');
    const endDateInput = document.getElementById('end_date');
    const mobileInput = document.getElementById('mobile');
    const bookButton = bookingForm ? bookingForm.querySelector('button[type="submit"]') : null;

    const updateBookButtonState = () => {
        if (!startDateInput || !endDateInput || !mobileInput || !bookButton) {
            console.log('One or more booking form elements not found.');
            return;
        }

        const startDate = new Date(startDateInput.value);
        const endDate = new Date(endDateInput.value);
        const mobile = mobileInput.value.trim();
        const now = new Date();
        const istOffset = 5.5 * 60;
        now.setMinutes(now.getMinutes() + now.getTimezoneOffset() + istOffset);

        const isDateValid = startDate > now && endDate > startDate;
        const isMobileValid = /^[0-9]{10}$/.test(mobile);

        console.log(`Date Valid: ${isDateValid}, Mobile Valid: ${isMobileValid}`);
        bookButton.disabled = !(isDateValid && isMobileValid);
        bookButton.title = bookButton.disabled ? 'Please ensure all fields are valid before booking.' : '';
        bookButton.classList.toggle('btn-secondary', bookButton.disabled);
        bookButton.classList.toggle('btn-primary', !bookButton.disabled);
    };

    if (startDateInput && endDateInput) {
        const now = new Date();
        const istOffset = 5.5 * 60;
        now.setMinutes(now.getMinutes() + now.getTimezoneOffset() + istOffset);
        const minStartDateTime = now.toISOString().slice(0, 16);
        startDateInput.setAttribute('min', minStartDateTime);

        startDateInput.addEventListener('change', () => {
            const startDate = new Date(startDateInput.value);
            const nowAdjusted = new Date();
            nowAdjusted.setMinutes(nowAdjusted.getMinutes() + nowAdjusted.getTimezoneOffset() + istOffset);

            if (startDate < nowAdjusted) {
                startDateInput.setCustomValidity('Start date and time must be in the future.');
                startDateInput.reportValidity();
                return;
            } else {
                startDateInput.setCustomValidity('');
            }

            const minEndDate = new Date(startDate);
            minEndDate.setHours(startDate.getHours() + 1);
            endDateInput.setAttribute('min', minEndDate.toISOString().slice(0, 16));

            const endDate = new Date(endDateInput.value);
            if (endDate <= startDate) {
                endDateInput.value = minEndDate.toISOString().slice(0, 16);
            }

            updateBookButtonState();
        });

        endDateInput.addEventListener('change', () => {
            const startDate = new Date(startDateInput.value);
            const endDate = new Date(endDateInput.value);

            if (endDate <= startDate) {
                endDateInput.setCustomValidity('End date and time must be after the start date and time.');
                endDateInput.reportValidity();
            } else {
                endDateInput.setCustomValidity('');
            }

            updateBookButtonState();
        });
    }

    if (mobileInput) {
        mobileInput.addEventListener('input', () => {
            const mobile = mobileInput.value.trim();
            if (!/^[0-9]{10}$/.test(mobile)) {
                mobileInput.setCustomValidity('Please enter a valid 10-digit mobile number.');
                mobileInput.reportValidity();
            } else {
                mobileInput.setCustomValidity('');
            }

            updateBookButtonState();
        });

        mobileInput.addEventListener('change', () => {
            const mobile = mobileInput.value.trim();
            if (!/^[0-9]{10}$/.test(mobile)) {
                mobileInput.setCustomValidity('Please enter a valid 10-digit mobile number.');
                mobileInput.reportValidity();
            } else {
                mobileInput.setCustomValidity('');
            }
            updateBookButtonState();
        });
    }

    if (bookingForm) {
        updateBookButtonState();

        bookingForm.addEventListener('submit', (e) => {
            const startDate = new Date(startDateInput.value);
            const endDate = new Date(endDateInput.value);
            const mobile = mobileInput.value.trim();
            const now = new Date();
            const istOffset = 5.5 * 60;
            now.setMinutes(now.getMinutes() + now.getTimezoneOffset() + istOffset);

            if (startDate < now) {
                e.preventDefault();
                alert('Start date and time cannot be in the past.');
                return;
            }

            if (endDate <= startDate) {
                e.preventDefault();
                alert('End date and time must be after the start date and time.');
                return;
            }

            if (!/^[0-9]{10}$/.test(mobile)) {
                e.preventDefault();
                alert('Please enter a valid 10-digit mobile number.');
                return;
            }
        });
    }

    // Search form validation
    const searchForm = document.querySelector('form[action="/search"]');
    if (searchForm) {
        const locationInput = searchForm.querySelector('#location');
        const searchButton = searchForm.querySelector('button[type="submit"]');

        const updateSearchButtonState = () => {
            const location = locationInput.value.trim();
            console.log(`Search Location: ${location}`);
            searchButton.disabled = !location;
            searchButton.classList.toggle('btn-secondary', searchButton.disabled);
            searchButton.classList.toggle('btn-primary', !searchButton.disabled);
        };

        locationInput.addEventListener('input', updateSearchButtonState);
        updateSearchButtonState();
    }

    // Notification handling
    const notificationItems = document.querySelectorAll('.notification-item');
    notificationItems.forEach(item => {
        item.addEventListener('click', async (e) => {
            e.preventDefault();
            const notificationId = item.getAttribute('data-notification-id');
            try {
                const response = await fetch(`/mark_notification_read/${notificationId}`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    }
                });
                const result = await response.json();
                if (result.success) {
                    item.classList.remove('unread');
                    const badge = document.querySelector('.notification-badge');
                    if (badge) {
                        let count = parseInt(badge.textContent) - 1;
                        badge.textContent = count;
                        if (count <= 0) {
                            badge.style.display = 'none';
                        }
                    }
                    // Redirect to the notification link if available
                    const href = item.getAttribute('href');
                    if (href) {
                        window.location.href = href;
                    }
                } else {
                    console.error('Failed to mark notification as read:', result.error);
                }
            } catch (error) {
                console.error('Error marking notification as read:', error);
            }
        });
    });
});