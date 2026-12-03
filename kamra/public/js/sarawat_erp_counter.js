// URLs launched by this hotel's counter switcher keep ERPNext's own opening and sales workflow.
(() => {
    if (window.location.hostname !== 'sarawatpark-final.frappe.cloud') return;
    const counter = new URLSearchParams(window.location.search).get('sarawat_counter');
    if (counter !== 'grocery' && counter !== 'laundry') return;

    const page = frappe.pages['point-of-sale'];
    const loadNative = page.on_page_load;
    const refreshNative = page.refresh;
    const filled = new WeakSet();
    const blocked = new WeakSet();
    const assigned = new WeakMap();
    const wrongShift = __('لديك وردية مفتوحة في منفذ آخر. أغلقها من منفذها قبل فتح هذا المنفذ.');

    function stop(wrapper, message) {
        blocked.add(wrapper);
        if (!wrapper.page) frappe.ui.make_app_page({parent: wrapper, title: __('نقطة البيع'), single_column: true, hide_sidebar: true});
        $(wrapper).find('.layout-main-section').empty().append($('<p class="p-4">').text(message));
    }

    async function fillOpening(context) {
        const dialog = window.cur_dialog;
        if (!dialog?.fields_dict.company || !dialog.fields_dict.pos_profile || !dialog.fields_dict.balance_details) return;
        // This named dialog exists only while the native POS opening form is visible.
        if (dialog.title !== __('Create POS Opening Entry') || filled.has(dialog)) return;
        filled.add(dialog);
        const {company, pos_profile, balance_details} = dialog.fields_dict;
        // The native profile onchange populates each opening amount with zero. Use the saved
        // tender names with a blank count so the cashier can enter the actual balance, including 0.
        pos_profile.df.onchange = undefined;
        dialog.disable_primary_action();
        try {
            await company.set_value(context.company);
            await pos_profile.set_value(context.profile);
            if (company.get_value() !== context.company || pos_profile.get_value() !== context.profile) {
                throw new Error('POS profile could not be selected');
            }
        } catch {
            frappe.msgprint(__('تعذّر تحديد ملف المنفذ. حدّث الصفحة لإعادة المحاولة.'));
            return;
        }
        dialog.set_df_property('company', 'read_only', 1);
        dialog.set_df_property('pos_profile', 'read_only', 1);
        balance_details.df.cannot_add_rows = true;
        balance_details.df.cannot_delete_rows = true;
        balance_details.df.fields.find(field => field.fieldname === 'mode_of_payment').read_only = 1;
        balance_details.df.data = context.modes.map(mode_of_payment => ({mode_of_payment}));
        balance_details.grid.refresh();
        const submitNative = dialog.primary_action;
        dialog.enable_primary_action();
        dialog.set_primary_action(__('تأكيد رصيد الافتتاح وفتح الوردية'), async values => {
            const rows = values.balance_details || [];
            if (rows.length !== context.modes.length || rows.some((row, i) => row.mode_of_payment !== context.modes[i]
                    || row.opening_amount == null || String(row.opening_amount).trim() === ''
                    || !Number.isFinite(Number(row.opening_amount)) || Number(row.opening_amount) < 0)) {
                frappe.msgprint(__('أدخل الرصيد الفعلي لكل طريقة دفع. اكتب 0 إذا لم يكن لها رصيد افتتاحي.'));
                return;
            }
            dialog.disable_primary_action();
            try { await submitNative.call(dialog, values); }
            finally { dialog.enable_primary_action(); }
        });
    }

    page.on_page_load = async function (wrapper) {
        try {
            const {message: context} = await frappe.call('kamra.sarawat_erp_counter.opening_context', {counter});
            if (!context?.allowed) {
                let reason = __('هذا المنفذ مخصص للكاشير المعيّن له. سجّل الدخول بحساب كاشير المنفذ.');
                if (context?.different_opening) reason = wrongShift;
                if (context?.inactive_outlet) reason = __('هذا المنفذ غير مفعّل في كمارا.');
                stop(wrapper, reason);
                return;
            }
            await frappe.require('point-of-sale.bundle.js');
            const proto = erpnext.PointOfSale.Controller.prototype;
            const prepareNative = proto.prepare_app_defaults;
            // A shift might open on a second device between the preflight and the native fetch.
            proto.prepare_app_defaults = function (opening, ...args) {
                const entry = assigned.get(this.page);
                if (entry && (opening?.pos_profile !== entry.context.profile || opening?.company !== entry.context.company)) {
                    stop(entry.wrapper, wrongShift);
                    return;
                }
                if (!entry) return prepareNative.call(this, opening, ...args);
                // ERPNext 16's POS initialization requests this single flag synchronously before its
                // first await. A counter cashier need not read the entire Stock Settings document.
                const getValue = frappe.db.get_value;
                frappe.db.get_value = function (doctype, name, field, ...rest) {
                    if (doctype === 'Stock Settings' && name === undefined && field === 'allow_negative_stock' && !rest.length) {
                        return Promise.resolve({message: {allow_negative_stock: entry.context.allow_negative_stock}});
                    }
                    return getValue.call(this, doctype, name, field, ...rest);
                };
                try { return prepareNative.call(this, opening, ...args); }
                finally { frappe.db.get_value = getValue; }
            };
            $(document).off('frappe.ui.Dialog:shown.sarawatNativeCounter')
                .on('frappe.ui.Dialog:shown.sarawatNativeCounter', () => {
                    if (frappe.get_route()[0] === 'point-of-sale' && !blocked.has(wrapper)) fillOpening(context);
                });
            loadNative.call(this, wrapper);
            assigned.set(wrapper.page, {wrapper, context});
        } catch {
            stop(wrapper, __('تعذّر تحميل إعدادات منفذ البيع. حدّث الصفحة لإعادة المحاولة.'));
        }
    };
    page.refresh = function (wrapper) {
        if (!blocked.has(wrapper) && wrapper.pos) return refreshNative.call(this, wrapper);
    };
})();
