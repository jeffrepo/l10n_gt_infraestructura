# -*- coding: utf-8 -*-
# from odoo import http


# class L10nGtInfraestructura(http.Controller):
#     @http.route('/l10n_gt_infraestructura/l10n_gt_infraestructura', auth='public')
#     def index(self, **kw):
#         return "Hello, world"

#     @http.route('/l10n_gt_infraestructura/l10n_gt_infraestructura/objects', auth='public')
#     def list(self, **kw):
#         return http.request.render('l10n_gt_infraestructura.listing', {
#             'root': '/l10n_gt_infraestructura/l10n_gt_infraestructura',
#             'objects': http.request.env['l10n_gt_infraestructura.l10n_gt_infraestructura'].search([]),
#         })

#     @http.route('/l10n_gt_infraestructura/l10n_gt_infraestructura/objects/<model("l10n_gt_infraestructura.l10n_gt_infraestructura"):obj>', auth='public')
#     def object(self, obj, **kw):
#         return http.request.render('l10n_gt_infraestructura.object', {
#             'object': obj
#         })

